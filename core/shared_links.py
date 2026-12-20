"""Links he shares in chat: what she can actually know about them.

She can't open a link. A shared card usually carries a title, though
("【20mm反坦克步枪VS龙卷风避难所，能挡住吗？ | Kentucky Ballistics-哔哩哔哩】 https://b23.tv/…"),
and a friend reacting to a shared video goes by that title. Without this note the model
tends to answer "我看。" and then never mention it again, or pretend it watched.
"""

from __future__ import annotations

import re

URL = re.compile(r"https?://[^\s<>\"'，。、）)】]+")
BRACKETED = re.compile(r"【([^】]{2,100})】")
QUOTED = re.compile(r"「([^」]{2,100})」")
# 分享文案里的 App 名括号（打开【小红书】App、【淘宝】），不是标题
APP_NAMES = ("淘宝", "天猫", "京东", "拼多多", "抖音", "快手", "闲鱼")
# 分享文案里的套话
BOILERPLATE = (
    re.compile(r"发布了一篇小红书笔记.*$"),
    re.compile(r"[，,]?\s*复制本条信息.*$"),
    re.compile(r"[，,]?\s*点击链接直接打开.*$"),
    re.compile(r"[，,]?\s*打开【[^】]*】\s*(?:App|APP|app)?.*$"),
)
SITE_TAGLINE = re.compile(r"\s*\|\s*小红书(?:\s*-\s*你的生活指南)?\s*$")
SITES = (
    (("b23.tv", "bilibili.com"), "B站", "-哔哩哔哩"),
    (("douyin.com", "iesdouyin"), "抖音", "-抖音"),
    (("xhslink", "xiaohongshu.com"), "小红书", "-小红书"),
    (("weibo.com", "weibo.cn"), "微博", "-微博"),
    (("zhihu.com",), "知乎", "-知乎"),
    (("youtube.com", "youtu.be"), "YouTube", "- YouTube"),
    (("music.163.com", "163cn.tv"), "网易云音乐", ""),
)


def shared_link(text: str) -> dict | None:
    """``{"url", "site", "title", "by"}`` for the first link in his message, or ``None``."""
    raw = str(text or "")
    found = URL.search(raw)
    if not found:
        return None
    url = found.group(0)
    site, suffix = "", ""
    for hosts, name, tail in SITES:
        if any(host in url for host in hosts):
            site, suffix = name, tail
            break
    title = _bracket_title(raw)
    if title is None:
        before, after = raw[: found.start()], raw[found.end() :]
        for pattern in BOILERPLATE:
            before = pattern.sub("", before)
            after = pattern.sub("", after)
        title = before + after
    title = re.sub(r"\s+", " ", title).strip(" ：:，,")
    title, tagline = SITE_TAGLINE.subn("", title)
    if suffix and title.endswith(suffix):
        title = title[: -len(suffix)].strip()
    by = ""
    if tagline and " | " not in title and " - " in title:
        # 小红书卡片：「标题 - 作者 | 小红书 - 你的生活指南」
        title, by = (part.strip() for part in title.rsplit(" - ", 1))
    if " | " in title:
        title, by = (part.strip() for part in title.rsplit(" | ", 1))
    if len(title) < 3 or title == site:
        title = ""
    return {"url": url, "site": site, "title": title[:80], "by": by[:40]}


def _is_app_name(text: str) -> bool:
    name = re.sub(r"\s*(?:App|APP|app)$", "", text.strip())
    return name in APP_NAMES or any(name == site for _hosts, site, _tail in SITES)


def _bracket_title(raw: str) -> str | None:
    """【标题】 或 「标题」 里的标题；只有 App/站点名的括号跳过。没有就返回 ``None``。"""
    for pattern in (BRACKETED, QUOTED):
        for match in pattern.finditer(raw):
            if not _is_app_name(match.group(1)):
                return match.group(1)
    return None


def link_note(text: str) -> str:
    """What to tell her about a link he just shared; ``""`` when there is none."""
    link = shared_link(text)
    if link is None:
        return ""
    where = f"{link['site']}的" if link["site"] else ""
    if link["title"]:
        about = f"一个{where}链接，标题是「{link['title']}」" + (f"（{link['by']}发的）" if link["by"] else "")
        react = "照着标题说你的第一反应：好奇、吐槽、猜里面会怎样都行，"
    else:
        about = f"一个{where}链接，看不出是什么"
        react = "可以直接问他这是啥、哪里好玩，"
    return (
        f"【他分享的链接】他发来{about}。你打不开链接，只看得到这些字。"
        + react
        + "不要说“我看了”“看完了”，也别只回“我看”就没下文。"
    )
