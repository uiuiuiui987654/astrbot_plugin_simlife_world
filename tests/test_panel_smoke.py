"""Headless-browser smoke test for the life panel (2D and 3D).

The panel is served by ``tools/panel_server.py``: real static files plus the
plugin's real ``LifeViewAPI.dispatch`` on a temp data dir with a demo
day. Needs Playwright with Chromium; skipped otherwise.

    pip install playwright && python -m playwright install --with-deps chromium
"""

from __future__ import annotations

import json
import os
import shutil
import sys
import tempfile
import time
import unittest
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))

try:
    from playwright.sync_api import sync_playwright
except ImportError:  # pragma: no cover - optional dependency
    sync_playwright = None

import panel_server  # noqa: E402

CHROMIUM_ARGS = ["--use-gl=angle", "--use-angle=swiftshader", "--enable-unsafe-swiftshader"]


def _executable() -> str | None:
    """Prefer Playwright's own Chromium; fall back to a system Chrome."""
    explicit = os.environ.get("PANEL_SMOKE_CHROME")
    if explicit:
        return explicit
    for candidate in ("google-chrome", "chromium", "chromium-browser"):
        found = shutil.which(candidate)
        if found:
            return found
    return None


def current_demo_activity(now: datetime) -> str:
    minute = now.hour * 60 + now.minute
    for start, end, activity, *_ in panel_server.DEMO_DAY:
        begin = int(start[:2]) * 60 + int(start[3:])
        finish = int(end[:2]) * 60 + int(end[3:])
        if begin <= minute < finish:
            return activity
    return ""


@unittest.skipIf(sync_playwright is None, "playwright is not installed")
class PanelSmokeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls._tmp = tempfile.TemporaryDirectory()
        cls.data_dir = Path(cls._tmp.name)
        cls.server, cls.url = panel_server.start(cls.data_dir)
        cls._pw = sync_playwright().start()
        try:
            cls.browser = cls._pw.chromium.launch(args=CHROMIUM_ARGS)
        except Exception:  # Playwright's browser not downloaded
            executable = _executable()
            if executable is None:
                cls._pw.stop()
                cls.server.shutdown()
                raise unittest.SkipTest("no Chromium available for Playwright")
            cls.browser = cls._pw.chromium.launch(executable_path=executable, args=CHROMIUM_ARGS)

    @classmethod
    def tearDownClass(cls):
        cls.browser.close()
        cls._pw.stop()
        cls.server.shutdown()
        cls._tmp.cleanup()

    def open(self, mode: str, *, at: str = ""):
        page = self.browser.new_page(viewport={"width": 1400, "height": 900})
        self.errors: list[str] = []
        page.on("pageerror", lambda error: self.errors.append(str(error)))
        page.add_init_script(f"localStorage.setItem('vl-render', '{mode}')")
        page.goto(self.url + ("/?time=" + at if at else "/"))
        # the first /api/state can take a few seconds on a cold CI runner
        page.wait_for_function(
            "name => (document.getElementById('persona') || {}).textContent.trim() === name",
            arg=panel_server.PERSONA,
            timeout=45000,
        )
        page.wait_for_function("document.querySelectorAll('#timeline > *').length > 1", timeout=20000)
        self.addCleanup(page.close)
        return page

    @staticmethod
    def use_menu(page, target: str):
        """Go through the ☰ 功能 menu like a user (the legacy toolbar is hidden)."""
        page.click("#menu-toggle")
        page.locator(f'#function-menu [data-menu-target="{target}"]').first.click()

    @staticmethod
    def switch_render_mode(page):
        """画面 3D/2D now lives on the system page (显示与其他)."""
        page.click("#menu-toggle")
        page.locator('#function-menu [data-menu-target="system-toggle"]').first.click()
        page.locator('[data-system-click="render-toggle"]').click()
        page.keyboard.press("Escape")

    def assertNoPageErrors(self):
        self.assertEqual(self.errors, [])

    def test_2d_panel_renders_real_state(self):
        page = self.open("2d")
        self.assertEqual(page.inner_text("#persona").strip(), panel_server.PERSONA)
        self.assertGreaterEqual(page.locator("#timeline > *").count(), len(panel_server.DEMO_DAY) - 1)
        activity = current_demo_activity(datetime.now())
        if activity:
            self.assertIn(activity, page.inner_text("#activity"))
        self.assertGreater(page.locator("#home-svg *").count(), 50)
        self.assertIn("2D", page.inner_text("#render-toggle"))
        self.assertEqual(page.locator(".bedroom-3d").count(), 0)
        self.assertFalse(page.evaluate("!!window.Room3D"), "3D scripts must not load in 2D mode")
        self.assertNoPageErrors()

    def test_3d_scene_mounts(self):
        page = self.open("3d")
        page.wait_for_selector(".bedroom-3d[data-ready]", timeout=60000)
        status = page.get_attribute(".bedroom-3d", "data-ready")
        self.assertNotEqual(status, "failed")
        self.assertIn("3D", page.inner_text("#render-toggle"))
        self.assertNoPageErrors()

    def test_3d_furniture_pick_and_orbit(self):
        page = self.open("3d", at="14:00")
        page.wait_for_selector(".bedroom-3d[data-ready=true]", timeout=60000)
        page.wait_for_function("""() => {
            const v = [...Room3D.instances.values()][0];
            return v && v.groups.sofa && v.groups.piano && v.groups.aquarium && v.host.dataset.frames;
        }""")
        viewport = page.locator(".bedroom-3d-viewport")
        viewport.scroll_into_view_if_needed()
        page.evaluate("window.testRoom = [...Room3D.instances.values()][0]")
        original = page.evaluate("[testRoom.orbit.theta,testRoom.orbit.distance]")
        viewport.press("ArrowRight")
        viewport.press("=")
        page.wait_for_function("old => testRoom.orbit.theta > old[0] && testRoom.orbit.distance < old[1]", arg=original)
        viewport.press("Home")
        page.wait_for_function("old => testRoom.orbit.theta === old[0] && testRoom.orbit.distance === old[1]", arg=original)
        page.wait_for_timeout(500)
        pos = page.evaluate("""() => {
            const p = testRoom.project('sofa');
            return [p.x,p.y,testRoom.pick({clientX:p.x,clientY:p.y})];
        }""")
        self.assertEqual(pos[2], "sofa")
        page.mouse.click(pos[0], pos[1])
        page.wait_for_selector("#item-popover:not(.hidden)", timeout=5000)
        self.assertEqual(page.inner_text("#item-name"), "沙发")
        self.assertNoPageErrors()

    def test_3d_idle_input_and_visibility(self):
        page = self.open("3d", at="14:00")
        page.wait_for_selector(".bedroom-3d[data-ready=true]", timeout=60000)
        viewport = page.locator(".bedroom-3d-viewport")
        viewport.scroll_into_view_if_needed()
        page.evaluate("""() => {
            const v = window.roomTest = [...Room3D.instances.values()][0];
            v.setEnvironment(Room3D.makeEnvironment({hour: 13, weather: 'clear'}));
            window.roomFrames = () => Number(v.host.dataset.frames);
        }""")
        page.wait_for_function("roomFrames() > 0 && roomTest.host.dataset.textureReady === 'true'")
        page.wait_for_timeout(2600)
        before = page.evaluate("roomFrames()")
        page.wait_for_timeout(350)
        self.assertEqual(page.evaluate("roomFrames()"), before)
        page.evaluate("""() => {
            window.fullWidth = roomTest.renderer.domElement.width;
            const vp = roomTest.host.querySelector('.bedroom-3d-viewport');
            for (let i = 0; i < 12; i++)
                vp.dispatchEvent(new WheelEvent('wheel', {deltaY: -1, cancelable: true}));
        }""")
        page.wait_for_function("n => roomFrames() > n", arg=before)
        page.wait_for_function("roomTest.renderer.domElement.width === fullWidth")
        page.evaluate("""() => {
            roomTest.setEnvironment(Room3D.makeEnvironment({hour: 17, weather: 'rain'}));
            roomTest.host.querySelector('[data-bed3d=plan]').click();
        }""")
        hidden = page.evaluate("roomFrames()")
        page.wait_for_timeout(550)
        self.assertEqual(page.evaluate("roomFrames()"), hidden)
        page.evaluate("roomTest.host.querySelector('[data-bed3d=plan]').click()")
        page.wait_for_function("n => roomFrames() > n", arg=hidden)
        self.assertEqual(page.evaluate("roomTest.host.dataset.weather"), "rain")
        self.assertNoPageErrors()

    def test_outdoor_3d_scripts_load_only_when_needed(self):
        # Pin the demo to the living room even when the real clock puts her in the park.
        page = self.open("3d", at="14:00")
        page.wait_for_selector(".bedroom-3d[data-ready]", timeout=60000)
        loaded = page.evaluate("[!!window.Destination3DModels, !!window.Room3DOutdoor, window.__VL_3D_QUALITY]")
        self.assertEqual(loaded[:2], [False, False], "home rooms must not pull in the outdoor/destination scripts")
        self.assertIn(loaded[2], {"high", "balanced", "low"})
        page.click("#scene-picker-toggle")  # the outside scenes are folded away by default
        page.click('#scene-chips [data-scene="beach"]')
        page.wait_for_function("!!window.Destination3DModels && !!window.Room3DOutdoor", timeout=60000)
        page.wait_for_selector(".bedroom-3d[data-ready]", timeout=60000)
        self.assertNoPageErrors()

    def test_switching_render_mode_rerenders_scene(self):
        page = self.open("2d")
        self.switch_render_mode(page)  # 2D -> auto
        self.switch_render_mode(page)  # auto -> 3D
        page.wait_for_selector(".bedroom-3d", timeout=60000)
        self.switch_render_mode(page)  # 3D -> 2D
        page.wait_for_function("document.querySelectorAll('.bedroom-3d').length === 0", timeout=10000)
        self.assertNoPageErrors()

    def test_talk_box_queues_an_interaction(self):
        page = self.open("2d")
        page.fill("#talk-input", "冒烟测试：在干嘛呢")
        page.click("#talk-send")
        requests_dir = self.data_dir / "interactions" / "requests"
        deadline = time.time() + 10
        texts: list[str] = []
        while time.time() < deadline and not texts:
            texts = [path.read_text(encoding="utf-8") for path in requests_dir.glob("*.json")] if requests_dir.exists() else []
            time.sleep(0.2)
        self.assertTrue(any("冒烟测试" in text for text in texts), texts)
        request = json.loads(next(text for text in texts if "冒烟测试" in text))
        self.assertEqual(request.get("persona"), panel_server.PERSONA)
        self.assertNoPageErrors()

    def test_mobile_chat_keeps_turns_and_recovers_drafts(self):
        page = self.open("2d")
        page.set_viewport_size({"width": 360, "height": 740})
        page.click("#menu-toggle")
        self.assertEqual(page.locator("#function-menu .function-grid button").count(), 10)
        self.assertTrue(page.locator("#function-menu").evaluate(
            "el => el.scrollWidth <= el.clientWidth && el.scrollHeight <= el.clientHeight"))
        page.click("#talk-open")
        self.assertTrue(page.locator("#talk-input").evaluate("el => el === document.activeElement"))
        posts = []

        def handle(route):
            if route.request.method == "POST":
                posts.append(route.request.post_data_json)
                route.fulfill(json={"ok": True, "id": f"it-chat-{len(posts)}"})
            elif len(posts) == 1:
                route.fulfill(json={"ok": True, "response": {"speech": "想听后来发生的事吗？"}})
            else:
                route.fulfill(json={"ok": True, "response": {"ok": False, "error": "这次没连上"}})

        page.route("**/__view/interact*", handle)
        page.fill("#talk-input", "上次那只猫 <b>呢</b>")
        page.dispatch_event("#talk-input", "keydown", {"key": "Enter", "isComposing": True})
        self.assertEqual(page.locator("#talk-log .mine").count(), 0)
        page.press("#talk-input", "Enter")
        page.wait_for_selector("#talk-log .answer")
        self.assertIn("<b>呢</b>", page.inner_text("#talk-log"))
        self.assertEqual(page.locator("#talk-log b").count(), 0)
        page.fill("#talk-input", "好")
        page.click("#talk-send")
        page.wait_for_selector("#talk-log .notice")
        self.assertEqual(posts[1]["previous_chat"], "it-chat-1")
        self.assertEqual(page.locator("#talk-log .answer").count(), 1)
        self.assertEqual(page.locator("#talk-log .pending").count(), 0)
        page.fill("#talk-input", "下一句")
        page.click("#talk-log .notice button")
        self.assertEqual(page.input_value("#talk-input"), "下一句")
        page.fill("#talk-input", "")
        page.click("#talk-log .notice button")
        self.assertEqual(page.input_value("#talk-input"), "好")
        self.assertNoPageErrors()

    def test_illustrated_furniture(self):
        page = self.open("2d", at="14:00")
        page.wait_for_selector('#home-svg .studio-item[data-id="sofa"]')
        self.assertEqual(page.inner_text(".room-zoom-value"), "120%")
        page.click('[data-room-view="in"]')
        self.assertEqual(page.inner_text(".room-zoom-value"), "140%")
        page.click('.floor-tab[data-floor="2"]')
        page.wait_for_selector('#home-svg .studio-item[data-id="bed"]')
        page.locator('#home-svg .studio-item[data-id="bed"]').click()
        page.wait_for_selector("#item-icon .home-mini")
        page.click("#item-close")
        page.set_viewport_size({"width": 360, "height": 740})
        self.use_menu(page, "items-toggle")
        page.wait_for_selector(".furniture-catalog .item-chip .home-mini")
        self.assertEqual(page.locator("#function-menu .home-mini").count(), 10)
        self.assertGreater(page.locator(".item-chip .home-mini").count(), 30)
        self.assertEqual(page.locator(".item-chip:not(:has(svg))").count(), 0)
        self.assertTrue(page.locator("#item-drawer").evaluate(
            "el => el.getBoundingClientRect().bottom <= innerHeight && el.scrollWidth <= el.clientWidth"
        ))
        page.fill("#item-search", "沙发")
        page.click('.item-chip[data-id="sofa"]')
        page.wait_for_selector("#item-icon .home-mini")
        self.assertIn("沙发", page.inner_text("#item-name"))
        self.assertTrue(page.evaluate("""() => {
            const image = HomeMiniatures.draw('bed', {color:'#7047bd'});
            return image.includes('#7047bd') && image.includes('feFlood') && !image.includes('@jade')
              && !HomeMiniatures.draw('unknown');
        }"""))
        self.assertNoPageErrors()

    def test_moved_actions_still_open(self):
        page = self.open("2d")
        self.use_menu(page, "shop-toggle")
        page.click("#wallet-toggle")
        page.wait_for_selector("#wallet-modal")
        self.assertFalse(page.is_visible("#shop-modal"))
        page.keyboard.press("Escape")
        self.assertNotRegex(page.inner_text("#status-brief"), r"\d|钱包")
        page.click("#status-open")
        page.wait_for_selector(".status-feeling")
        self.assertEqual(page.locator(".status-meter, .status-wallet, .status-trend").count(), 0)
        page.keyboard.press("Escape")
        for target, modal in (("shop-toggle", "shop"), ("garage-toggle", "garage"),
                              ("trips-open", "trips"), ("health-open", "health"),
                              ("affection-pill", "relations"), ("weekly-toggle", "weekly")):
            page.click("#status-open")
            page.click(f'[data-status-target="{target}"]')
            page.wait_for_selector(f"#{modal}-modal", timeout=5000)
            page.keyboard.press("Escape")
        page.click("#status-open")
        page.locator("[data-status-activity]").first.click()
        page.wait_for_selector("#activity-modal")
        page.keyboard.press("Escape")
        page.click("#outfit-open")
        page.wait_for_selector("#outfit-modal")
        page.keyboard.press("Escape")
        self.use_menu(page, "system-toggle")
        page.click("#persona-open")
        page.wait_for_selector("#persona-modal")
        self.assertFalse(page.is_visible("#system-modal"))
        self.assertNoPageErrors()

    def test_toolbar_panels_open_without_errors(self):
        page = self.open("2d")
        targets = page.eval_on_selector_all(
            "#function-menu [data-menu-target]", "nodes => nodes.map(node => node.dataset.menuTarget)"
        )
        skip = {"render-toggle", "anim-toggle", "camera-toggle"}  # toggles, or need a drawing API
        for target in dict.fromkeys(targets):
            if target in skip:
                continue
            with self.subTest(target=target):
                self.use_menu(page, target)
                page.wait_for_timeout(400)
                page.keyboard.press("Escape")
                page.wait_for_timeout(150)
        self.assertNoPageErrors()


if __name__ == "__main__":
    unittest.main()
