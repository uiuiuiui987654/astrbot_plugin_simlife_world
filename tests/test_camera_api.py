"""The camera's call to the drawing endpoint: where it posts, and saying why no photo came back."""

import socket
import unittest
from types import SimpleNamespace

from aiohttp import web

from astrbot_plugin_simlife_world.core import camera_photo

PIXEL = "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg=="
STATE = {"now": {"activity": "看书", "location": "客厅", "room": "客厅", "kind": "home"}, "persona": "p"}


class Address(unittest.TestCase):
    def test_a_base_address_gets_the_images_path(self):
        full = "http://127.0.0.1:8189/v1/images/generations"
        # what was in a real config: every photo failed with the proxy's 404 "unsupported path"
        for typed in ("http://127.0.0.1:8189", "http://127.0.0.1:8189/", "127.0.0.1:8189", "http://127.0.0.1:8189/v1",
                      "http://127.0.0.1:8189/v1/", "http://127.0.0.1:8189/v1/images", full, ""):
            self.assertEqual(camera_photo.normalize_api_url(typed), full, typed)

    def test_another_services_own_path_is_left_alone(self):
        self.assertEqual(
            camera_photo.normalize_api_url("https://api.example.com/custom/draw?x=1"), "https://api.example.com/custom/draw?x=1"
        )
        self.assertEqual(
            camera_photo.normalize_api_url("https://api.example.com/v1"), "https://api.example.com/v1/images/generations"
        )


class Format(unittest.TestCase):
    def test_the_standard_request(self):
        body = camera_photo.request_body("m", "a cat", "lowres", "864x1152")
        self.assertEqual(body, {"model": "m", "prompt": "a cat", "n": 1, "size": "864x1152", "negative_prompt": "lowres"})

    def test_where_the_negative_list_goes(self):
        inline = camera_photo.request_body("m", "a cat", "lowres, text", "", mode=camera_photo.negative_mode("写进提示词"))
        self.assertEqual(inline, {"model": "m", "prompt": "a cat. Do not include: lowres, text.", "n": 1})
        off = camera_photo.request_body("m", "a cat", "lowres", "1024x1024", mode=camera_photo.negative_mode("不发送"))
        self.assertEqual(off, {"model": "m", "prompt": "a cat", "n": 1, "size": "1024x1024"})
        self.assertEqual(camera_photo.negative_mode("参数"), camera_photo.NEGATIVE_FIELD)
        self.assertEqual(camera_photo.negative_mode("whatever"), camera_photo.NEGATIVE_FIELD)

    def test_extra_parameters_from_the_settings(self):
        extra = camera_photo.parse_extra_body('{"steps": 28, "response_format": "b64_json", "model": "x", "prompt": "y"}')
        self.assertEqual(extra, {"steps": 28, "response_format": "b64_json"})  # model and prompt stay the plugin's
        body = camera_photo.request_body("m", "a cat", "", "", extra=extra)
        self.assertEqual(body, {"model": "m", "prompt": "a cat", "n": 1, "steps": 28, "response_format": "b64_json"})
        for bad in ("", "not json", "[1, 2]", None):
            self.assertEqual(camera_photo.parse_extra_body(bad), {})

    def test_the_shapes_a_response_comes_in(self):
        read = camera_photo.image_from_response
        self.assertEqual(read({"data": [{"url": "https://x/y.png"}]}), "https://x/y.png")
        self.assertEqual(read({"data": [{"b64_json": "AAAA"}]}), "data:image/png;base64,AAAA")
        self.assertEqual(read({"images": [{"url": "https://x/z.png"}]}), "https://x/z.png")
        self.assertEqual(read({"data": ["AAAA"]}), "data:image/png;base64,AAAA")
        for empty in ({}, {"data": []}, {"data": [{}]}, None, "text"):
            self.assertEqual(read(empty), "")


class Endpoint(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.seen = []

        async def images(request):
            body = await request.json()
            self.seen.append(body["model"])
            if body["model"] == "broken":
                return web.json_response({"error": {"message": "unknown model: broken"}}, status=400)
            if body["model"] == "empty":
                return web.json_response({"data": []})
            return web.json_response({"data": [{"b64_json": PIXEL}]})

        async def not_found(request):
            return web.json_response({"error": {"message": "unsupported path: "}}, status=404)

        app = web.Application()
        app.router.add_post(camera_photo.IMAGES_PATH, images)
        app.router.add_route("*", "/{tail:.*}", not_found)
        self.runner = web.AppRunner(app)
        await self.runner.setup()
        site = web.TCPSite(self.runner, "127.0.0.1", 0)
        await site.start()
        self.base = "http://127.0.0.1:%s" % site._server.sockets[0].getsockname()[1]

    async def asyncTearDown(self):
        await self.runner.cleanup()

    def plugin(self, **settings):
        return SimpleNamespace(config={"camera_settings": {"api_url": self.base, "model": "moss", "timeout_seconds": 30, **settings}})

    async def test_a_photo_with_only_the_base_address_configured(self):
        result = await camera_photo.generate(self.plugin(), STATE, target=camera_photo.TARGET_ROOM)
        self.assertTrue(result["ok"], result)
        self.assertTrue(result["image"].startswith("data:image/png;base64,"))
        self.assertEqual(self.seen, ["moss"])

    async def test_the_next_model_is_tried_and_the_reason_is_kept(self):
        result = await camera_photo.generate(self.plugin(model="broken, moss"), STATE, target=camera_photo.TARGET_CHARACTER)
        self.assertTrue(result["ok"], result)
        self.assertEqual(self.seen, ["broken", "moss"])

    async def test_the_owner_is_told_why(self):
        result = await camera_photo.generate(self.plugin(model="broken, empty"), STATE, target=camera_photo.TARGET_ROOM)
        self.assertFalse(result["ok"])
        self.assertIn("HTTP 400", result["error"])
        self.assertIn("unknown model: broken", result["error"])
        self.assertIn("模型 empty：接口没有返回图片", result["error"])
        self.assertEqual(result["api_url"], self.base + camera_photo.IMAGES_PATH)

    async def test_a_strict_service_gets_the_negatives_in_the_prompt_instead(self):
        # the real OpenAI images API: 400 "Unknown parameter: 'negative_prompt'"
        bodies = []

        async def strict(request):
            body = await request.json()
            bodies.append(body)
            if "negative_prompt" in body:
                return web.json_response({"error": {"message": "Unknown parameter: 'negative_prompt'."}}, status=400)
            return web.json_response({"data": [{"b64_json": PIXEL}]})

        app = web.Application()
        app.router.add_post("/v1/images/generations", strict)
        runner = web.AppRunner(app)
        await runner.setup()
        site = web.TCPSite(runner, "127.0.0.1", 0)
        await site.start()
        self.addAsyncCleanup(runner.cleanup)
        base = "http://127.0.0.1:%s" % site._server.sockets[0].getsockname()[1]
        result = await camera_photo.generate(
            self.plugin(api_url=base, model="gpt-image-1", negative_prompt="lowres, watermark"), STATE, target=camera_photo.TARGET_ROOM
        )
        self.assertTrue(result["ok"], result)
        self.assertEqual(len(bodies), 2)
        self.assertNotIn("negative_prompt", bodies[1])
        self.assertIn("Do not include: lowres, watermark", bodies[1]["prompt"])

    async def test_a_wrong_path_shows_the_404(self):
        result = await camera_photo.generate(self.plugin(api_url=self.base + "/draw"), STATE, target=camera_photo.TARGET_ROOM)
        self.assertFalse(result["ok"])
        self.assertIn("HTTP 404", result["error"])
        self.assertIn("unsupported path", result["error"])

    async def test_a_service_that_is_not_running(self):
        with socket.socket() as probe:
            probe.bind(("127.0.0.1", 0))
            free = probe.getsockname()[1]
        result = await camera_photo.generate(
            self.plugin(api_url=f"http://127.0.0.1:{free}"), STATE, target=camera_photo.TARGET_ROOM
        )
        self.assertFalse(result["ok"])
        self.assertIn("连不上", result["error"])
        self.assertIn("绘图服务没启动", result["error"])


if __name__ == "__main__":
    unittest.main()
