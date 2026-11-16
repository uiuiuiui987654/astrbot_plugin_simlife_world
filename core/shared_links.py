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
    bracket = BRACKETED.search(raw)
    title = bracket.group(1) if bracket else (raw[: found.start()] + raw[found.end() :])
    title = re.sub(r"\s+", " ", title).strip(" ：:，,")
    if suffix and title.endswith(suffix):
        title = title[: -len(suffix)].strip()
    by = ""
    if " | " in title:
        title, by = (part.strip() for part in title.rsplit(" | ", 1))
    if len(title) < 3:
        title = ""
    return {"url": url, "site": site, "title": title[:80], "by": by[:40]}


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
