"""观察窗相机：根据用户拍到的目标 + 当前模拟人生状态生成照片。

提示词的拼装在 ``camera_prompt``；这里负责调用绘图接口和处理返回的图片。
"""

from __future__ import annotations

import asyncio
import base64
import json
import logging
import mimetypes
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit, urlunsplit

import aiohttp

from .privacy import resolve_secret

# re-exported for callers that still use camera_photo.<name>
from .camera_prompt import (  # noqa: F401
    ACTIVITY_EN,
    ANIME_STYLE,
    COMFY_PROXY_URL,
    DEFAULT_CHARACTER,
    DEFAULT_CHARACTER_PROMPT,
    DEFAULT_NEGATIVE_PROMPT,
    DEFAULT_STYLE_PROMPT,
    ITEM_EN,
    OUTDOOR_MARKERS,
    OUTDOOR_SCENES,
    OUTFIT_EN,
    ROOM_EN,
    ROOM_ENV_EN,
    TARGET_CHARACTER,
    TARGET_ITEM,
    TARGET_ROOM,
    _at_home,
    _clean,
    _english_activity,
    _english_item_name,
    _english_outfit,
    _english_pose,
    _english_room,
    _english_room_name,
    _english_time_light,
    _english_weather,
    _furniture_environment,
    _is_bathing,
    _is_napping,
    _is_outdoor,
    _is_sleeping,
    _is_workout,
    _item_description_for_weather,
    _outdoor_context,
    _scene_from_snapshot_location,
    _snapshot_is_home,
    _time_negative_prompt,
    _time_period,
    build_anime_prompt,
    build_anime_scene_prompt,
    build_environment,
    build_prompt,
    camera_settings,
    compose_style_prompt,
    join_tags,
    negative_for,
    is_riding,
    persona_visual_from_prompt,
    pose_hint_for_snapshot,
)

logger = logging.getLogger("astrbot")

IMAGE_API_KEY_ENV = "SIMLIFE_IMAGE_API_KEY"

_IMAGE_SIGNATURES = (
    (b"\x89PNG\r\n\x1a\n", "image/png"),
    (b"\xff\xd8\xff", "image/jpeg"),
    (b"GIF87a", "image/gif"),
    (b"GIF89a", "image/gif"),
)


def _image_mime(data: bytes) -> str:
    """The image type from the file's first bytes, or "" when it is not an image."""
    for signature, mime in _IMAGE_SIGNATURES:
        if data.startswith(signature):
            return mime
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "image/webp"
    return ""


def _local_image(path: Path) -> str:
    """A local image file as a data URL; anything that is not really an image gives ""."""
    try:
        data = path.read_bytes()
    except OSError:
        return ""
    if not data or len(data) > 16 * 1024 * 1024:
        return ""
    mime = _image_mime(data)
    if not mime:
        return ""
    return "data:%s;base64,%s" % (mime, base64.b64encode(data).decode("ascii"))


def extract_image(result: dict[str, Any]) -> str:
    """从万象画卷返回的图片数据里提取可在页面展示的地址。"""
    images = result.get("images")
    if not isinstance(images, list) or not images:
        return ""
    image = images[0]
    if not isinstance(image, dict):
        return ""
    for key in ("url", "image_url", "data_url"):
        value = str(image.get(key) or "").strip()
        if value.startswith(("http://", "https://", "data:image")):
            return value
    file_path = str(image.get("file_path") or "").strip()
    if file_path:
        return _local_image(Path(file_path))
    return ""


async def _materialize_image(image: str) -> str:
    """把远程图片下载为内联 data URL，避免 WebUI 的跨域/CSP 导致裂图。"""
    if not image:
        return ""
    if image.startswith("data:image"):
        return image
    if image.startswith(("http://", "https://")):
        try:
            timeout = aiohttp.ClientTimeout(total=60)
            async with aiohttp.ClientSession(timeout=timeout) as session:
                async with session.get(image) as response:
                    if response.status != 200:
                        return image
                    data = await response.read()
                    if not data or len(data) > 16 * 1024 * 1024:
                        return image
                    content_type = str(
                        response.headers.get("Content-Type") or ""
                    ).strip()
                    if not content_type.startswith("image/"):
                        content_type = (
                            mimetypes.guess_type(image.split("?")[0])[0]
                            or "image/png"
                        )
                    return "data:%s;base64,%s" % (
                        content_type,
                        base64.b64encode(data).decode("ascii"),
                    )
        except Exception:
            # 下载失败时退回原地址，至少给页面一次机会直接加载。
            logger.debug("[模拟人生] _materialize_image 出错，已忽略", exc_info=True)
            return image
    # 接口返回的「地址」可能是任意本地路径：只认真正的图片文件，免得把别的文件当照片发出去
    return _local_image(Path(image))


IMAGES_PATH = "/v1/images/generations"


def normalize_api_url(value: Any) -> str:
    """The address to POST to.

    The setting is the full endpoint, but people paste the service's base address
    ("http://127.0.0.1:8189", ".../v1"): the proxy then answers 404 "unsupported path" and
    every photo failed. A bare host or a ".../v1" base gets the images path added.
    """
    url = str(value or "").strip() or COMFY_PROXY_URL
    if "://" not in url:
        url = "http://" + url
    parts = urlsplit(url)
    path = parts.path.rstrip("/")
    if not path:
        path = IMAGES_PATH
    elif path.endswith("/v1"):
        path += "/images/generations"
    elif path.endswith("/v1/images"):
        path += "/generations"
    return urlunsplit((parts.scheme, parts.netloc, path, parts.query, ""))


def _why(model: str, problem: str) -> str:
    return f"模型 {model}：{problem}"


# How the "what not to draw" list reaches the service. The OpenAI images API has no such
# parameter; most self-hosted and anime services take "negative_prompt"; language models
# (gpt-image, DALL·E, Qwen-encoder models) only understand it written out in the prompt.
NEGATIVE_FIELD = "field"
NEGATIVE_INLINE = "inline"
NEGATIVE_OFF = "off"
NEGATIVE_MODES = {
    "field": NEGATIVE_FIELD, "参数": NEGATIVE_FIELD, "negative_prompt": NEGATIVE_FIELD, "": NEGATIVE_FIELD,
    "inline": NEGATIVE_INLINE, "写进提示词": NEGATIVE_INLINE, "prompt": NEGATIVE_INLINE,
    "off": NEGATIVE_OFF, "不发送": NEGATIVE_OFF, "none": NEGATIVE_OFF,
}
RESERVED_BODY_KEYS = frozenset({"model", "prompt"})


def negative_mode(value: Any) -> str:
    return NEGATIVE_MODES.get(str(value or "").strip().lower(), NEGATIVE_FIELD)


def parse_extra_body(value: Any) -> dict[str, Any]:
    """Extra request parameters from the settings (a JSON object: steps, cfg, response_format ...)."""
    if isinstance(value, dict):
        extra = value
    else:
        text = str(value or "").strip()
        if not text:
            return {}
        try:
            extra = json.loads(text)
        except ValueError:
            logger.warning("[模拟人生] 相机设置里的「附加请求参数」不是合法的 JSON，已忽略")
            return {}
    if not isinstance(extra, dict):
        return {}
    return {str(key): item for key, item in extra.items() if str(key) not in RESERVED_BODY_KEYS}


def request_body(
    model: str, prompt: str, negative_prompt: str, size: str, *, mode: str = NEGATIVE_FIELD, extra: dict[str, Any] | None = None
) -> dict[str, Any]:
    """An OpenAI ``/v1/images/generations`` request; the negative list goes where ``mode`` says."""
    negative = str(negative_prompt or "").strip()
    body: dict[str, Any] = {"model": model, "prompt": prompt, "n": 1}
    if str(size or "").strip():
        body["size"] = str(size).strip()
    if negative and mode == NEGATIVE_FIELD:
        body["negative_prompt"] = negative
    elif negative and mode == NEGATIVE_INLINE:
        body["prompt"] = f"{prompt}. Do not include: {negative}."
    body.update(extra or {})
    return body


def image_from_response(payload: Any) -> str:
    """The first picture in an images response: ``data[0].url`` / ``b64_json``, or ``images[0]`` (some hosts)."""
    if not isinstance(payload, dict):
        return ""
    items = payload.get("data") or payload.get("images") or []
    if isinstance(items, dict):
        items = [items]
    if not isinstance(items, list) or not items:
        return ""
    first = items[0]
    if isinstance(first, str):
        return first.strip() if first.startswith(("http://", "https://", "data:image")) else "data:image/png;base64," + first.strip()
    if not isinstance(first, dict):
        return ""
    for key in ("url", "image_url", "data_url"):
        value = str(first.get(key) or "").strip()
        if value:
            return value
    for key in ("b64_json", "b64", "base64", "image"):
        value = str(first.get(key) or "").strip()
        if value:
            return value if value.startswith("data:image") else "data:image/png;base64," + value
    return ""


def _rejects_negative(status: int, body: str) -> bool:
    """A strict service (the real OpenAI API) answers 400 "Unknown parameter: 'negative_prompt'"."""
    return status in (400, 422) and "negative" in str(body or "").lower()


async def _generate_via_proxy(
    prompt: str,
    *,
    models: tuple[str, ...] = ("moss",),
    size: str = "864x1152",
    negative_prompt: str = DEFAULT_NEGATIVE_PROMPT,
    api_url: str = COMFY_PROXY_URL,
    api_key: str = "",
    timeout_seconds: int = 240,
    errors: list[str] | None = None,
    negative_mode: str = NEGATIVE_FIELD,
    extra_body: dict[str, Any] | None = None,
) -> str:
    """调用本机 ComfyUI OpenAI 代理的二次元引擎。

    默认优先 MOSS-Image（细节和复杂构图更好），失败时退回 Illustrious。
    每个模型为什么没出图记进 ``errors``，由调用方显示给主人。
    """
    seconds = max(30, int(timeout_seconds or 240))
    timeout = aiohttp.ClientTimeout(total=seconds)
    headers = (
        {"Authorization": f"Bearer {api_key}"} if str(api_key or "").strip() else None
    )
    endpoint = normalize_api_url(api_url)
    problems = errors if errors is not None else []
    for model in models:
        try:
            async with aiohttp.ClientSession(timeout=timeout) as session:
                mode = negative_mode
                payload: Any = None
                for _attempt in range(2):
                    body = request_body(model, prompt, negative_prompt, size, mode=mode, extra=extra_body)
                    async with session.post(endpoint, headers=headers, json=body) as response:
                        if response.status == 200:
                            try:
                                payload = await response.json(content_type=None)
                            except ValueError:
                                problems.append(_why(model, "接口返回的不是 JSON"))
                            break
                        text = " ".join((await response.text()).split())[:160]
                        if mode == NEGATIVE_FIELD and _rejects_negative(response.status, text):
                            # this service has no negative_prompt parameter: say it in the prompt instead
                            logger.info("[模拟人生] 绘图接口不接受 negative_prompt 参数，改为写进提示词 model=%s", model)
                            mode = NEGATIVE_INLINE
                            continue
                        problems.append(_why(model, f"接口返回 HTTP {response.status}" + (f"（{text}）" if text else "")))
                        break
                if payload is None:
                    continue
                url = image_from_response(payload)
                if not url:
                    problems.append(_why(model, "接口没有返回图片"))
                    continue
                image = await _materialize_image(url)
                if image:
                    return image
                problems.append(_why(model, "图片生成了但取不回来"))
        except asyncio.TimeoutError:
            problems.append(_why(model, f"等了 {seconds} 秒还没出图"))
        except aiohttp.ClientConnectionError as exc:
            problems.append(_why(model, f"连不上 {endpoint}（绘图服务没启动？{type(exc).__name__}）"))
        except Exception as exc:
            logger.debug("[模拟人生] _generate_via_proxy 出错", exc_info=True)
            problems.append(_why(model, f"{type(exc).__name__}: {str(exc)[:120]}"))
    if problems:
        logger.warning("[模拟人生] 相机没出图 接口=%s %s", endpoint, "；".join(problems))
    return ""


async def draw(plugin: Any, prompt: str, *, size: str = "768x768") -> str:
    """One free picture through the configured drawing endpoint (what hangs in a frame at home).

    Returns a data URL, or ``""`` when no picture came back; nothing is shown to him either way.
    """
    settings = camera_settings(getattr(plugin, "config", None))
    model_text = str(settings.get("model") or "moss").strip()
    models = tuple(part.strip() for part in model_text.split(",") if part.strip()) or ("moss",)
    try:
        timeout_seconds = int(settings.get("timeout_seconds") or 240)
    except (TypeError, ValueError):
        timeout_seconds = 240
    return await _generate_via_proxy(
        prompt,
        models=models,
        size=size,
        negative_prompt=str(settings.get("negative_prompt") or DEFAULT_NEGATIVE_PROMPT).strip(),
        api_url=str(settings.get("api_url") or COMFY_PROXY_URL).strip(),
        api_key=resolve_secret(settings.get("api_key"), fallback_env=IMAGE_API_KEY_ENV),
        timeout_seconds=timeout_seconds,
        errors=[],
        negative_mode=negative_mode(settings.get("negative_mode")),
        extra_body=parse_extra_body(settings.get("extra_body")),
    )


async def generate(
    plugin: Any,
    state: dict[str, Any],
    *,
    target: str,
    item: dict[str, Any] | None = None,
    home_items: list[dict[str, Any]] | None = None,
    persona_visual: str = "",
    extra_prompt: str = "",
) -> dict[str, Any]:
    """Generate a photo through the plugin's configured drawing endpoint."""
    settings = camera_settings(getattr(plugin, "config", None))
    full_style = compose_style_prompt(settings)
    scene_style = str(
        settings.get("style_prompt") or DEFAULT_STYLE_PROMPT
    ).strip()
    prompt, mode, caption = build_prompt(
        state,
        target=target,
        item=item,
        home_items=home_items,
        persona_visual=persona_visual,
        style_prompt=full_style if target == TARGET_CHARACTER else scene_style,
        extra_prompt=extra_prompt,
    )
    api_url = str(settings.get("api_url") or COMFY_PROXY_URL).strip()
    # 支持 env:NAME / ${NAME}，留空时读环境变量 SIMLIFE_IMAGE_API_KEY
    api_key = resolve_secret(settings.get("api_key"), fallback_env=IMAGE_API_KEY_ENV)
    model_text = str(settings.get("model") or "moss").strip()
    models = tuple(
        part.strip() for part in model_text.split(",") if part.strip()
    ) or ("moss",)
    character_size = str(settings.get("size_character") or "864x1152").strip()
    scene_size = str(settings.get("size_scene") or "1152x864").strip()
    try:
        timeout_seconds = int(settings.get("timeout_seconds") or 240)
    except (TypeError, ValueError):
        timeout_seconds = 240
    base_negative = str(
        settings.get("negative_prompt") or DEFAULT_NEGATIVE_PROMPT
    ).strip()
    now = state.get("now") if isinstance(state.get("now"), dict) else {}
    raw_now = f"{now.get('activity') or ''} {now.get('location') or ''}"
    walking_transit = any(
        word in raw_now for word in ("步行", "走路", "散步", "撑伞", "走回家", "路上")
    ) and not is_riding(raw_now) and (
        str(now.get("scene") or "") == "transit"
        or "路上" in str(now.get("location") or "")
    )
    if walking_transit:
        base_negative += (
            ", train interior, bus interior, car interior, vehicle cabin, "
            "row of seats, inside a vehicle"
        )
    # what this photo must not show: "no text", "no skirt" used to sit in the positive prompt
    negative = negative_for(
        state,
        target=target,
        prompt=prompt,
        base=base_negative,
        style=full_style if target == TARGET_CHARACTER else scene_style,
    )
    problems: list[str] = []
    how = dict(negative_mode=negative_mode(settings.get("negative_mode")), extra_body=parse_extra_body(settings.get("extra_body")))
    if target == TARGET_CHARACTER:
        anime_image = await _generate_via_proxy(
            prompt,
            models=models,
            size=character_size,
            negative_prompt=negative,
            api_url=api_url,
            api_key=api_key,
            timeout_seconds=timeout_seconds,
            errors=problems,
            **how,
        )
        if anime_image:
            return {
                "ok": True,
                "image": anime_image,
                "caption": caption,
                "prompt": prompt,
                "negative_prompt": negative,
                "target": target,
                "mode": "moss-anime",
            }
    if target in (TARGET_ITEM, TARGET_ROOM):
        scene_image = await _generate_via_proxy(
            prompt,
            models=models,
            size=scene_size,
            negative_prompt=negative,
            api_url=api_url,
            api_key=api_key,
            timeout_seconds=timeout_seconds,
            errors=problems,
            **how,
        )
        if scene_image:
            return {
                "ok": True,
                "image": scene_image,
                "caption": caption,
                "prompt": prompt,
                "negative_prompt": negative,
                "target": target,
                "mode": "moss-scene",
            }
    reason = "；".join(problems[:3])
    return {
        "ok": False,
        "error": (
            f"相机显影失败：{reason}。请检查插件相机设置里的绘图接口地址和模型。"
            if reason
            else "相机显影失败，请检查插件相机设置里的绘图接口、模型和提示词"
        ),
        "reasons": problems,
        "api_url": normalize_api_url(api_url),
    }
