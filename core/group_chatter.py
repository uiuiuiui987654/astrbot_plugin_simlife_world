"""What a group has been saying since she last spoke, from AstrBot's own group message history.

With 群里分享自己的见闻 switched off she only chimes in on the group's talk. The LLM conversation
holds just the messages that reached her, so the group's own chatter comes from AstrBot's
platform message history (kept when AstrBot's group chat history is on). No chatter there
means she says nothing: in a simulated run she otherwise posted "口渴得像海底，谁来倒杯水？"
into a quiet group.
"""

from __future__ import annotations

import re
from datetime import datetime, timedelta, timezone
from typing import Any

WINDOW = timedelta(minutes=40)
# a scheduled group message (not an answer to a line just said) only picks up talk this fresh
FRESH_WINDOW = timedelta(minutes=12)
# older lines say how old they are, so the model can tell the talk now from talk that has died down
# (she answered 「打牌」 from 23 minutes back right under someone's 「卧槽」)
AGE_MARK = timedelta(minutes=5)
MAX_LINES = 12


# what she cannot see stays in the line as a mark: 「[图片] 大卡」 read as 「大卡」 made her answer
# 「243公里那得跑到外省去了」 about a screenshot of 243 kcal
PLACEHOLDERS = {"image": "[图片]", "video": "[视频]", "file": "[文件]", "record": "[语音]", "forward": "[转发]"}
_PLAIN_MARKS = {"[Image]": "[图片]", "[Video]": "[视频]", "[File]": "[文件]", "[Record]": "[语音]", "[Forward]": "[转发]"}
# an emoji alone says nothing
EMPTY_MARKS = ("[Face]", "[表情]")


def _text(content: Any) -> str:
    parts = content.get("message") if isinstance(content, dict) else content
    if not isinstance(parts, list):
        return ""
    texts = []
    for part in parts:
        if not isinstance(part, dict):
            continue
        kind = str(part.get("type") or "").lower()
        if kind == "plain":
            texts.append(str(part.get("text") or ""))
        elif kind == "at" and part.get("name"):
            texts.append("@" + str(part["name"]))
        elif kind in PLACEHOLDERS:
            texts.append(PLACEHOLDERS[kind])
    text = " ".join(" ".join(texts).split())
    for mark, shown in _PLAIN_MARKS.items():
        text = text.replace(mark, shown)
    return text


# Another bot in the group (a member's GPT白曜 comments on nearly every picture): she read its line as
# the group's talk and said the same thing nine seconds later (「好赢就少说话，多截战绩。」→「好赢就多截点」).
# Its lines are neither a reason to chime in nor talk to answer. ``group_reply_settings.other_bots``
# lists them by QQ number or name; a name that says it is a bot counts without being listed.
# 名字以 AI 结尾的群友是别人的机器人（616114052 的「羊毛AI」，一天上百条）
BOT_NAME = re.compile(r"gpt|(?<![a-z])bot(?![a-z])|机器人|ai助手|小助手|(?<![a-z])ai\s*$", re.I)


def is_other_bot(sender_id: Any, sender_name: Any, listed: Any = ()) -> bool:
    sender_id, sender_name = str(sender_id or "").strip(), str(sender_name or "").strip()
    listed = {str(value).strip() for value in listed or () if str(value).strip()}
    if sender_id and sender_id in listed or sender_name and sender_name in listed:
        return True
    return bool(sender_name) and bool(BOT_NAME.search(sender_name))


def _is_hers(row: Any) -> bool:
    content = getattr(row, "content", None)
    kind = content.get("type") if isinstance(content, dict) else ""
    return kind == "bot" or str(getattr(row, "sender_id", "") or "") == "bot"


def _when(row: Any) -> datetime | None:
    value = getattr(row, "created_at", None)
    if not isinstance(value, datetime):
        return None
    return value if value.tzinfo else value.replace(tzinfo=timezone.utc)  # AstrBot stores UTC


# A death, an emergency: nothing she says unasked belongs there, whatever the model thinks (one
# local model answered 「我外婆昨晚走了」 with a joke).
GRAVE = re.compile(
    r"去世|过世|离世|节哀|葬礼|追悼|遗体|病危|抢救|急救|自杀|轻生|不想活|想死了算|跳楼(?!价)|割腕|确诊.{0,6}癌|癌症|车祸|报警|"
    r"(?:外婆|外公|姥姥|姥爷|奶奶|爷爷|[我他她](?:爸|妈|父亲|母亲)(?!的))[^，。！？!?]{0,8}(?:走了|没了|不在了)"
)
# Talk she stays out of, whatever the model thinks: politics and official news (she joked about a
# member's nickname next to a 人民日报 link; one of the groups was banned once), and dirty or "地狱"
# jokes about children (「13岁，介绍给我」「太地狱了——」 → 「这梗接得，我直接噎住」).
OFF_LIMITS = re.compile(
    r"人民日报|新华社|央视新闻|新闻联播|外交部|国务院|党中央|总书记|共产党|习近平|政治局|台独|港独|藏独|疆独|"
    r"唱空中国|反华|辱华|六四事件|八九六四|89六四|政府(?:报告|工作)|领导人|"
    # 「六四开」是分成，「未成年防沉迷」是游戏设置：不算
    r"地狱笑话|地狱梗|太地狱|好地狱|萝莉|幼女|恋童|未成年(?!人?(?:模式|防沉迷|保护|充值|退款|认证))|童工|[0-9一二三四五六七八九十两]+岁[^。！？!?]{0,6}(?:妹妹|介绍给我)"
)
CHAIN = 3  # the same line this many times is a repeat chain, not talk


def lines_since_her(
    rows: list[Any], now: datetime, spoke_at: datetime | None = None, window: timedelta | None = None,
    *, bots: Any = (), owners: Any = (),
) -> list[str]:
    """``name: text`` of the others' recent messages after her last one, oldest first.

    ``rows`` may come in any order: AstrBot's manager returns them oldest first, its database newest
    first. Reading them as newest first made the oldest of 40 rows end the search, so she found a
    busy group silent and never chimed in. ``spoke_at`` is when she last said
    anything there that the history doesn't hold (a message of her own, an echo by a repeater plugin).
    Lines older than ``AGE_MARK`` start with how old they are (``[20分钟前] ``). Lines by another bot
    (``bots``, see ``is_other_bot``) are left out; her owner's (``owners``: QQ numbers) say so.
    """
    current = now.astimezone(timezone.utc)
    since = current - (window or WINDOW)
    if spoke_at is not None:
        since = max(since, spoke_at.astimezone(timezone.utc))
    owners = {str(value) for value in owners or ()}
    found: list[tuple[str, str, str]] = []
    timed = [(moment, row) for row in rows or () if (moment := _when(row)) is not None]
    timed.sort(key=lambda pair: (pair[0], getattr(pair[1], "id", None) or 0), reverse=True)
    for moment, row in timed:
        if _is_hers(row) or moment < since:
            break
        sender_id = str(getattr(row, "sender_id", "") or "")
        raw_name = str(getattr(row, "sender_name", "") or "")
        if is_other_bot(sender_id, raw_name, bots):
            continue
        text = _text(getattr(row, "content", None))
        if not text or text in EMPTY_MARKS:
            continue
        name = raw_name.strip()[:16] or "群友"
        if sender_id and sender_id in owners:
            name += "（你的主人）"
        age = current - moment
        mark = f"[{int(age.total_seconds() // 60)}分钟前] " if age >= AGE_MARK else ""
        found.append((mark, name, text[:80]))
        if len(found) >= MAX_LINES:
            break
    said = [text for _, _, text in found]
    if any(GRAVE.search(text) or OFF_LIMITS.search(text) for text in said):
        return []
    # "哈哈哈" from five people: chiming in on a repeat chain is what the repeater is for
    return [f"{mark}{name}：{text}" for mark, name, text in reversed(found) if said.count(text) < CHAIN]


async def recent(
    context: Any, umo: str, now: datetime, spoke_at: datetime | None = None, window: timedelta | None = None,
    *, bots: Any = (), owners: Any = (),
) -> list[str]:
    """The group's recent talk for ``umo``; ``[]`` when AstrBot keeps none or nobody spoke."""
    manager = getattr(context, "message_history_manager", None)
    if manager is None:
        return []
    platform_id = str(umo).split(":", 1)[0]
    rows = await manager.get(platform_id=platform_id, user_id=str(umo), page=1, page_size=40)
    return lines_since_her(list(rows or ()), now, spoke_at, window, bots=bots, owners=owners)
