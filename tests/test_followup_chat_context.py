"""Test when private chat receives saved dates through its request hook."""

import asyncio
from datetime import datetime
from types import SimpleNamespace

import pytest

from astrbot_plugin_simlife_world.core import followups
from astrbot_plugin_simlife_world.core.mixins import hooks
from astrbot_plugin_simlife_world.core.mixins.reply_delay import EXTRA

NOW = datetime(2026, 11, 23, 10)
FRIEND = "qq:FriendMessage:1"
INTERVIEW = "昨天聊过面试"


class TemporaryText(SimpleNamespace):
    def mark_as_temp(self):
        return self


@pytest.mark.parametrize(
    "origin,turn,history,expected",
    [
        (FRIEND, ("晚安",), [INTERVIEW], None),
        (FRIEND, ("几点了？",), [INTERVIEW], None),
        (FRIEND, ("考试什么时候？",), [INTERVIEW], "考试"),
        (FRIEND, ("笔试几点来着？",), [], "面试"),
        (FRIEND, ("那改到几点了？",), [INTERVIEW], "面试"),
        (FRIEND, ("结果呢？",), [INTERVIEW, "聊聊菜单"], None),
        (FRIEND, ("笔试最近有消息吗？", "后来怎么样？"), ["聊聊菜单"], "面试"),
        (FRIEND, ("笔试最近有消息吗？", "晚安"), [], None),
        ("qq:GroupMessage:1", ("面试几点？",), [], None),
    ],
)
def test_timeline_note_matches_current_private_topic(tmp_path, monkeypatch, origin, turn, history, expected):
    for session in {FRIEND, origin}:
        followups.note_message(tmp_path, session, "明天下午3点面试", NOW)
        followups.note_message(tmp_path, session, "后天上午10点考试", NOW)

    reads = []

    async def immediate(function, *args, **kwargs):
        reads.append(kwargs.get("topics"))
        return function(*args, **kwargs)

    monkeypatch.setattr(asyncio, "to_thread", immediate)
    monkeypatch.setattr(hooks, "TextPart", TemporaryText)
    plugin = hooks.HooksMixin()
    plugin.data_dir = tmp_path
    plugin.config = {}
    plugin._now = lambda: NOW
    extras = {
        EXTRA + "applied": len(turn) > 1,
        EXTRA + "messages": [SimpleNamespace(prompt=message) for message in turn],
    }
    event = SimpleNamespace(unified_msg_origin=origin, message_str=turn[-1], get_extra=extras.get)
    req = SimpleNamespace(
        contexts=[
            {"role": "user", "content": [{"type": "text", "text": message}]}
            for message in history
        ] + [{"role": "assistant", "content": "好的"}],
        extra_user_content_parts=[],
    )
    asyncio.run(plugin._add_timeline_note(event, req))

    if expected is None:
        assert req.extra_user_content_parts == []
        assert reads == []
    else:
        assert reads == [{expected}]
        (note,) = req.extra_user_content_parts
        assert {topic for topic in ("面试", "考试") if topic in note.text} == {expected}
