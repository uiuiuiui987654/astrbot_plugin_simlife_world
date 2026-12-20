"""What a picture at home shows, once she has changed it.

「把卧室那幅月亮挂画换成我俩的合照」 has to end up as something the panel can draw. The words she
used are kept as they are (the name on the frame, what she is told hangs there); this module
turns them into what the drawing code needs: a motif (two people, a moon, flowers …), whether
it is a photo or a painting, a palette and a seed, so two different pictures of the same motif
do not look alike. When a drawing service is configured (the camera's), a real picture is
generated as well and replaces the drawn one once it is ready.
"""

from __future__ import annotations

import base64
import binascii
import hashlib
import io
import re
import logging
import zlib
from pathlib import Path
from typing import Any

logger = logging.getLogger("astrbot")

# the frames and canvases of the house: home_items.json ids whose "content" is a picture
ART_ITEMS = (
    "moon_art",
    "wall_art",
    "gallery",
    "dining_art",
    "hall_art",
    "canvas_0",
    "canvas_1",
    "canvas_r",
)

# first match wins: 「我俩在海边的合照」 is two people, 「海边日落」 a sunset, 「山水」 a mountain
MOTIFS: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("couple", ("合照", "合影", "我俩", "我们俩", "咱俩", "咱们俩", "两个人", "情侣", "双人", "结婚照", "婚纱照", "和你的", "和他的", "跟你的")),
    ("portrait", ("自拍", "单人照", "肖像", "人像", "写真", "证件照", "我的照片", "你的照片", "他的照片", "她的照片", "大头照")),
    ("cat", ("猫",)),
    ("dog", ("狗", "柯基", "柴犬", "金毛")),
    ("whale", ("鲸", "海豚", "金鱼", "锦鲤", "鱼")),
    ("night", ("月", "星空", "夜空", "银河", "星星", "极光", "流星")),
    ("sun", ("日出", "日落", "夕阳", "晚霞", "朝霞", "太阳", "黄昏")),
    ("snow", ("雪", "冰川", "冬天", "冬日")),
    ("flower", ("花", "向日葵", "玫瑰", "樱", "郁金香", "荷", "梅", "菊", "薰衣草")),
    ("tree", ("树", "森林", "竹", "叶", "龟背竹", "绿植", "盆栽", "草地")),
    ("mountain", ("山", "风景", "田野", "草原", "峡谷", "漓江", "桂林", "瀑布", "古镇")),
    ("sea", ("海", "浪", "沙滩", "泳池", "水面", "湖", "江", "河", "船", "码头")),
    ("city", ("城市", "街", "夜景", "高楼", "巷", "天际线", "霓虹")),
    ("food", ("蛋糕", "水果", "草莓", "静物", "咖啡", "面包", "甜点")),
    ("text", ("字", "书法", "海报", "便签", "标语", "日历", "乐谱", "地图")),
)

PALETTES: dict[str, tuple[str, ...]] = {
    "couple": ("#f6e9dc", "#e9b9b0", "#8fa7c4", "#f2d38f", "#6d5a66"),
    "portrait": ("#f3e8ee", "#c9b6dc", "#f0c9cf", "#f2d38f", "#6d5a66"),
    "cat": ("#f4ead9", "#e2a765", "#6d5a4c", "#a8b89d", "#f6f1e7"),
    "dog": ("#eef1e4", "#d9b98a", "#7a5f48", "#9fbccb", "#f6f1e7"),
    "whale": ("#dcecf2", "#6f9fc0", "#3d6485", "#f6f1e7", "#bcd8ee"),
    "night": ("#2f3a5c", "#4f5d7a", "#f6e7b4", "#beacc6", "#ffffff"),
    "sun": ("#f8d9a8", "#f2a66b", "#e37b5a", "#7d6b8f", "#fff2c9"),
    "snow": ("#e6eef4", "#bcd0de", "#7d9aab", "#ffffff", "#5f7e9b"),
    "flower": ("#f6efe2", "#e8a0a6", "#f2d38f", "#8fae84", "#c98f8a"),
    "tree": ("#eef3e3", "#8fae84", "#6f9468", "#c9a57c", "#dfe9c9"),
    "mountain": ("#e6efe9", "#a8b89d", "#7d9a8c", "#f2d38f", "#c9d9cf"),
    "sea": ("#e2f0f2", "#8fc1d1", "#5f95b5", "#f3e3bf", "#ffffff"),
    "city": ("#e8e4ee", "#8d86a8", "#5e5a7d", "#f2d38f", "#c9c2dc"),
    "food": ("#f8efe0", "#e8857a", "#f2d38f", "#8fae84", "#c99f73"),
    "text": ("#f8f3e6", "#4c4a50", "#c8786a", "#d9cdb4", "#8e8578"),
    "photo": ("#eef0e8", "#a8b89d", "#9fbccb", "#f2d38f", "#ffffff"),
    "abstract": ("#f3ead9", "#c8abc2", "#94b3a1", "#e3c27a", "#7fb3e6"),
}

_PHOTO = re.compile(r"照|拍立得|合影|写真|自拍")
_LEADING = re.compile(r"^(?:那|这|一)?(?:张|幅|副|个|面)?(?:新的?)?")
MAX_NAME = 16
MAX_CONTENT = 60


def motif_of(content: str) -> str:
    text = str(content or "")
    for motif, words in MOTIFS:
        if any(word in text for word in words):
            return motif
    return "photo" if _PHOTO.search(text) else "abstract"


def title_of(content: str) -> str:
    """The short name the frame goes by: 「一张我俩的合照」 → 「我俩的合照」."""
    text = re.sub(r"\s+", "", str(content or ""))
    text = re.split(r"[，,。；;！!？?\n（(]", text, maxsplit=1)[0]
    trimmed = _LEADING.sub("", text, count=1)
    name = trimmed if len(trimmed) >= 2 else text
    return name[:MAX_NAME]


def describe(content: str) -> dict[str, Any]:
    """Everything the panel needs to draw ``content``."""
    text = str(content or "").strip()[:MAX_CONTENT]
    motif = motif_of(text)
    return {
        "title": title_of(text),
        "content": text,
        "motif": motif,
        "kind": "photo" if _PHOTO.search(text) or motif in ("couple", "portrait", "photo") else "painting",
        "palette": list(PALETTES.get(motif, PALETTES["abstract"])),
        "seed": zlib.crc32(text.encode("utf-8")) % 997,
    }


# ---------------------------------------------------------------- a real picture, when a drawing service is there

MOTIF_TAGS = {
    "couple": "1girl and 1boy, couple, side by side, smiling, upper body, looking at viewer, photo of two people",
    "portrait": "1girl, solo, portrait, upper body, smiling, looking at viewer",
    "cat": "a cute cat, no humans",
    "dog": "a cute dog, no humans",
    "whale": "a whale swimming in the deep blue sea, no humans",
    "night": "crescent moon, starry night sky, no humans, scenery",
    "sun": "sunset, glowing sky, scenery, no humans",
    "snow": "snowy landscape, winter, scenery, no humans",
    "flower": "flowers, still life, no humans",
    "tree": "green trees, forest, scenery, no humans",
    "mountain": "mountains, river, landscape, scenery, no humans",
    "sea": "sea, waves, beach, scenery, no humans",
    "city": "city street, skyline, scenery, no humans",
    "food": "still life, dessert on a table, no humans",
    "text": "calligraphy scroll, ink, no humans",
    "photo": "scenery, landscape photo, no humans",
    "abstract": "abstract painting, soft color blocks, no humans",
}

_ASCII = re.compile(r"^[\x20-\x7e]+$")
IMAGE_DIR = "home_art"
MAX_IMAGE_BYTES = 420 * 1024
THUMB_SIZE = 512


def image_prompt(art: dict[str, Any], *, hint: str = "", character: str = "", style: str = "") -> str:
    """The drawing prompt for ``art``; ``hint`` is an English description when the chat model gave one."""
    motif = str(art.get("motif") or "abstract")
    parts = [str(style or "").strip(), MOTIF_TAGS.get(motif, MOTIF_TAGS["abstract"])]
    if motif in ("couple", "portrait") and str(character or "").strip():
        parts.append(str(character).strip())
    hint = str(hint or "").strip()[:240]
    if hint and _ASCII.match(hint):
        parts.append(hint)
    parts.append("framed photograph" if art.get("kind") == "photo" else "painting, canvas texture")
    return ", ".join(part for part in parts if part)


def image_path(data_dir: Path, persona: str, item_id: str) -> Path:
    key = hashlib.sha1(f"{persona}::{item_id}".encode("utf-8")).hexdigest()[:16]
    return Path(data_dir) / IMAGE_DIR / f"{key}.img"


def _decode(image: str) -> bytes:
    text = str(image or "")
    if not text.startswith("data:image") or "," not in text:
        return b""
    try:
        return base64.b64decode(text.split(",", 1)[1], validate=False)
    except (binascii.Error, ValueError):
        return b""


def shrink(image: str) -> bytes:
    """``image`` (a data URL) as a small JPEG; ``b""`` when it cannot be made small enough to keep."""
    raw = _decode(image)
    if not raw:
        return b""
    try:
        from PIL import Image  # AstrBot ships Pillow; without it only a small original is kept
    except Exception:
        logger.debug("[模拟人生] 没有 Pillow，家里的画按原图保存", exc_info=True)
        return raw if len(raw) <= MAX_IMAGE_BYTES else b""
    try:
        with Image.open(io.BytesIO(raw)) as picture:
            picture = picture.convert("RGB")
            picture.thumbnail((THUMB_SIZE, THUMB_SIZE))
            out = io.BytesIO()
            picture.save(out, format="JPEG", quality=82)
            return out.getvalue()
    except Exception:
        logger.debug("[模拟人生] 家里的画缩小失败，按原图保存", exc_info=True)
        return raw if len(raw) <= MAX_IMAGE_BYTES else b""


def save_image(data_dir: Path, persona: str, item_id: str, image: str) -> bool:
    data = shrink(image)
    if not data:
        return False
    path = image_path(data_dir, persona, item_id)
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
    except OSError:
        return False
    return True


def drop_image(data_dir: Path, persona: str, item_id: str) -> None:
    try:
        image_path(data_dir, persona, item_id).unlink()
    except OSError:
        pass


def load_image(data_dir: Path, persona: str, item_id: str) -> str:
    """The stored picture as a data URL for the panel, or ``""``."""
    try:
        data = image_path(data_dir, persona, item_id).read_bytes()
    except OSError:
        return ""
    if not data or len(data) > MAX_IMAGE_BYTES:
        return ""
    mime = "image/png" if data.startswith(b"\x89PNG") else "image/jpeg"
    return f"data:{mime};base64,{base64.b64encode(data).decode('ascii')}"
