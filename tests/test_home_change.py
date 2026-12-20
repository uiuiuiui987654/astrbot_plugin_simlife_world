"""She changes the house from the chat: the picture she names is really swapped, and the panel sees it.

12-16 he said 「丢了 换我俩合照」 about the moon picture and she agreed; two days later the moon
picture was still on the wall and she straightened it again.
"""

import asyncio
import tempfile
import unittest
from datetime import datetime, timedelta
from pathlib import Path
from types import SimpleNamespace

from astrbot_plugin_simlife_world.core import home_art, home_change, home_decor, view_state
from astrbot_plugin_simlife_world.core.human_style import HOME_CHANGE_RULE
from astrbot_plugin_simlife_world.core.message_generator import at_home
from astrbot_plugin_simlife_world.core.mixins.incoming import not_a_message
from astrbot_plugin_simlife_world.core.models import TimelineItem
from astrbot_plugin_simlife_world.main import SimLifeWorldPlugin

P = "大肥鱼"
NOW = datetime(2026, 12, 18, 20, 0)
UMO = "qq:FriendMessage:1"


def house(tmp: Path) -> list[dict]:
    items, _ = view_state.load_home_items(tmp / "plans.json", P, apply_overrides=False)
    return items


def shown(tmp: Path, item_id: str, now: datetime = NOW) -> dict:
    items, _ = view_state.load_home_items(tmp / "plans.json", P, now=now)
    return next(item for item in items if item["id"] == item_id)


class HomeChangeCase(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp = Path(self._tmp.name)
        self.items = house(self.tmp)

    def tearDown(self):
        self._tmp.cleanup()

    def change(self, **kwargs):
        kwargs.setdefault("now", NOW)
        return home_change.apply(self.tmp, P, self.items, **kwargs)


class WhatThePictureShows(unittest.TestCase):
    def test_words_become_something_to_draw(self):
        cases = {
            "我俩的合照": ("couple", "photo", "我俩的合照"),
            "一张海边日落的油画": ("sun", "painting", "海边日落的油画"),
            "那幅向日葵": ("flower", "painting", "向日葵"),
            "橘猫的照片": ("cat", "photo", "橘猫的照片"),
            "月亮": ("night", "painting", "月亮"),
            "乱七八糟的色块": ("abstract", "painting", "乱七八糟的色块"),
        }
        for words, (motif, kind, title) in cases.items():
            with self.subTest(words):
                art = home_art.describe(words)
                self.assertEqual((art["motif"], art["kind"], art["title"]), (motif, kind, title))
                self.assertEqual(len(art["palette"]), 5)
        self.assertNotEqual(home_art.describe("向日葵")["seed"], home_art.describe("玫瑰花")["seed"])

    def test_prompt_for_a_real_picture(self):
        art = home_art.describe("我俩的合照")
        prompt = home_art.image_prompt(art, hint="warm light, sofa", character="silver hair", style="anime")
        for part in ("anime", "couple", "silver hair", "warm light, sofa", "framed photograph"):
            self.assertIn(part, prompt)
        self.assertNotIn("中文", home_art.image_prompt(art, hint="中文提示"))


class SwappingAPicture(HomeChangeCase):
    def test_the_moon_picture_becomes_their_photo(self):
        before = home_decor.revision(self.tmp, P, NOW)
        result = self.change(target="卧室的月亮挂画", action="换内容", content="我俩的合照")
        self.assertTrue(result["ok"], result)
        self.assertIn("换好了", result["message"])
        item = shown(self.tmp, "moon_art")
        self.assertEqual(item["name"], "我俩的合照")
        self.assertEqual(item["original_name"], "月亮挂画")
        self.assertEqual(item["art"]["motif"], "couple")
        self.assertIn("原来是月亮挂画", item["description"])
        self.assertNotEqual(home_decor.revision(self.tmp, P, NOW), before)
        lines = home_decor.changes(self.items, self.tmp, P, NOW)
        self.assertEqual(len(lines), 1)
        self.assertIn("月亮挂画已经换成了「我俩的合照」", lines[0])

    def test_the_frame_answers_to_its_new_and_old_name(self):
        self.change(target="月亮挂画", content="我俩的合照")
        for words in ("那张合照", "月亮挂画", "卧室墙上的画"):
            with self.subTest(words):
                result = self.change(target=words, content="海边日落")
                self.assertTrue(result["ok"], result)
                self.assertEqual(result["item_id"], "moon_art")
        art = shown(self.tmp, "moon_art")["art"]
        self.assertEqual((art["content"], art["motif"]), ("海边日落", "sun"))

    def test_a_picture_needs_its_room_when_there_are_several(self):
        result = self.change(target="那幅画", content="向日葵")
        self.assertFalse(result["ok"])
        self.assertIn("卧室的月亮挂画", result["message"])
        self.assertIn("客厅的装饰画", result["message"])
        here = self.change(target="那幅画", content="向日葵", here="卧室")
        self.assertEqual(here.get("item_id"), "moon_art")
        studio = self.change(target="画室的画", content="一只鲸鱼")
        self.assertTrue(studio["ok"], studio)

    def test_nothing_is_made_up(self):
        self.assertFalse(self.change(target="不存在的雕像", content="别的")["ok"])
        self.assertFalse(self.change(target="月亮挂画", action="换内容", content="")["ok"])
        self.assertEqual(home_decor.overrides(self.tmp, P), {})

    def test_out_of_the_house_it_waits_until_she_is_home(self):
        back = NOW + timedelta(hours=2)
        result = self.change(target="月亮挂画", content="我俩的合照", back_home_at=back)
        self.assertTrue(result["ok"] and result["pending"])
        self.assertIn("别说已经换好了", result["message"])
        self.assertEqual(shown(self.tmp, "moon_art")["name"], "月亮挂画")
        self.assertIn("到家就换", home_decor.changes(self.items, self.tmp, P, NOW)[0])
        waiting = home_decor.revision(self.tmp, P, NOW)
        later = back + timedelta(minutes=1)
        self.assertEqual(shown(self.tmp, "moon_art", later)["name"], "我俩的合照")
        self.assertNotEqual(home_decor.revision(self.tmp, P, later), waiting)
        self.assertIn("已经换成了", home_decor.changes(self.items, self.tmp, P, later)[0])
        self.assertFalse(self.change(target="沙发", action="挪动", room="书房", back_home_at=back)["ok"])

    def test_back_to_how_it_was(self):
        self.change(target="月亮挂画", content="我俩的合照")
        result = self.change(target="卧室的合照", action="恢复原样")
        self.assertTrue(result["ok"], result)
        self.assertEqual(shown(self.tmp, "moon_art")["name"], "月亮挂画")
        self.assertEqual(home_decor.changes(self.items, self.tmp, P, NOW), [])

    def test_moving_the_frame_keeps_the_picture(self):
        self.change(target="月亮挂画", content="我俩的合照")
        home_decor.place(self.tmp, P, "moon_art", "书房", 0.4, 0.4)
        item = shown(self.tmp, "moon_art")
        self.assertEqual((item["room"], item["name"]), ("书房", "我俩的合照"))

    def test_a_real_picture_replaces_the_drawn_one(self):
        look = self.change(target="月亮挂画", content="我俩的合照")["look"]
        png = "data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg=="
        self.assertTrue(home_art.save_image(self.tmp, P, "moon_art", png))
        self.assertTrue(home_decor.mark_picture(self.tmp, P, "moon_art", look["changed_at"]))
        self.assertTrue(shown(self.tmp, "moon_art")["art"]["image"])
        self.assertTrue(home_art.load_image(self.tmp, P, "moon_art").startswith("data:image/"))
        # swapped again while an older picture was being drawn: that picture is not this content's
        self.change(target="月亮挂画", content="向日葵", now=NOW + timedelta(minutes=5))
        self.assertEqual(home_art.load_image(self.tmp, P, "moon_art"), "")
        self.assertFalse(home_decor.mark_picture(self.tmp, P, "moon_art", look["changed_at"]))


class MovingAndStoring(HomeChangeCase):
    def test_move_store_and_take_out(self):
        moved = self.change(target="沙发", action="挪动", room="书房")
        self.assertTrue(moved["ok"], moved)
        self.assertEqual(shown(self.tmp, "sofa")["room"], "书房")
        self.assertIn("沙发从客厅挪到了书房", home_decor.changes(self.items, self.tmp, P, NOW))
        stored = self.change(target="客厅的装饰画", action="收起")
        self.assertTrue(stored["ok"], stored)
        items, _ = view_state.load_home_items(self.tmp / "plans.json", P, now=NOW)
        self.assertNotIn("wall_art", [item["id"] for item in items])
        self.assertTrue(self.change(target="客厅的装饰画", action="放回")["ok"])
        self.assertEqual(shown(self.tmp, "wall_art")["name"], "装饰画")
        self.assertFalse(self.change(target="沙发", action="挪动", room="月球")["ok"])

    def test_other_pieces_carry_a_note(self):
        result = self.change(target="床", action="换内容", content="蓝色格子床单")
        self.assertTrue(result["ok"] and not result["picture"], result)
        bed = shown(self.tmp, result["item_id"])
        self.assertIn("蓝色格子床单", bed["description"])
        self.assertNotIn("art", bed)


class WordsAndTheHouse(HomeChangeCase):
    def test_said_done(self):
        said = {
            "把卧室那幅月亮挂画换成了我俩的合照": ("卧室那幅月亮挂画", "我俩的合照"),
            "客厅的装饰画换成向日葵了": ("客厅的装饰画", "向日葵"),
            "刚到家，顺手把画室的画换成了一只鲸鱼，看着顺眼多了": ("画室的画", "一只鲸鱼"),
        }
        for text, expected in said.items():
            with self.subTest(text):
                self.assertEqual(home_change.said_swap(text), expected)

    def test_plans_and_questions_are_not_changes(self):
        for text in (
            "要不把卧室的画换成我俩的合照",
            "回去就把月亮挂画换成合照",
            "明天把画换成了合照再说",
            "卧室的画换成合照了吗",
            "你把头像换成了猫",
            "今天游完泳好累",
        ):
            with self.subTest(text):
                self.assertIsNone(home_change.said_swap(text))

    def test_the_house_follows_what_she_said(self):
        result = home_change.follow_words(self.tmp, P, self.items, "把卧室那幅月亮挂画换成了向日葵", now=NOW)
        self.assertTrue(result and result["ok"])
        self.assertEqual(shown(self.tmp, "moon_art")["art"]["motif"], "flower")
        # saying it again is not a second change
        self.assertIsNone(home_change.follow_words(self.tmp, P, self.items, "卧室的画换成了向日葵", now=NOW))
        # which picture is not clear: nothing is touched
        self.assertIsNone(home_change.follow_words(self.tmp, P, self.items, "把画换成了星空", now=NOW))


class WhenSheIsHome(unittest.TestCase):
    def test_next_time_at_home(self):
        timeline = (
            TimelineItem("a", "08:00", "17:00", "在家收拾", "二楼·卧室"),
            TimelineItem("b", "17:00", "19:00", "游泳", "游泳馆"),
            TimelineItem("c", "19:00", "23:00", "回家休息", "一楼·客厅"),
        )
        self.assertIsNone(home_change.home_arrival(timeline, datetime(2026, 12, 18, 10, 0), at_home))
        self.assertEqual(
            home_change.home_arrival(timeline, datetime(2026, 12, 18, 18, 0), at_home), datetime(2026, 12, 18, 19, 0)
        )
        self.assertIsNone(home_change.home_arrival((), NOW, at_home))


def tool_plugin(tmp: Path, timeline=(), now: datetime = NOW):
    plugin = object.__new__(SimLifeWorldPlugin)
    plugin.data_dir = tmp
    plugin.config = {"camera_settings": {"home_art_enable": False}, "schedule_settings": {}}
    plugin.personas = SimpleNamespace(resolve=lambda umo: _resolved())
    plugin._now = lambda: now
    plan = SimpleNamespace(timeline=timeline, status="ok") if timeline else None
    plugin.storage = SimpleNamespace(get_plan=lambda date, persona: plan)
    return plugin


async def _resolved():
    return SimpleNamespace(id=P, prompt="")


class TheTool(HomeChangeCase):
    def event(self, umo=UMO):
        extras = {}
        return SimpleNamespace(
            unified_msg_origin=umo, set_extra=extras.__setitem__, get_extra=lambda key, default=None: extras.get(key, default)
        )

    def test_she_swaps_it_in_the_chat(self):
        plugin, event = tool_plugin(self.tmp), self.event()
        reply = asyncio.run(plugin.change_home(event, target="卧室的月亮挂画", action="换内容", content="我俩的合照"))
        self.assertIn("换好了", reply)
        self.assertTrue(event.get_extra("simlife_home_changed"))
        self.assertEqual(shown(self.tmp, "moon_art")["name"], "我俩的合照")
        note = plugin._home_changes_note(P, NOW)
        self.assertIn("【家里现在和原来不一样的地方】", note)
        self.assertIn("我俩的合照", note)

    def test_at_the_pool_it_is_promised_for_tonight(self):
        timeline = (
            TimelineItem("b", "17:00", "21:00", "游泳", "游泳馆"),
            TimelineItem("c", "21:00", "23:00", "回家休息", "二楼·卧室"),
        )
        plugin = tool_plugin(self.tmp, timeline)
        reply = asyncio.run(plugin.change_home(self.event(), target="月亮挂画", content="我俩的合照"))
        self.assertIn("21:00", reply)
        self.assertIn("别说已经换好了", reply)
        self.assertEqual(shown(self.tmp, "moon_art")["name"], "月亮挂画")
        self.assertEqual(shown(self.tmp, "moon_art", NOW + timedelta(hours=2))["name"], "我俩的合照")

    def test_not_in_a_group(self):
        plugin = tool_plugin(self.tmp)
        reply = asyncio.run(plugin.change_home(self.event("qq:GroupMessage:9"), target="月亮挂画", content="合照"))
        self.assertIn("私聊", reply)
        self.assertEqual(home_decor.overrides(self.tmp, P), {})

    def test_the_rule_names_the_tool(self):
        self.assertIn("change_home", HOME_CHANGE_RULE)

    def test_the_panel_state_carries_the_revision(self):
        first = view_state.build_state(self.tmp / "plans.json", P, now=NOW)["home_revision"]
        self.change(target="月亮挂画", content="我俩的合照")
        self.assertNotEqual(view_state.build_state(self.tmp / "plans.json", P, now=NOW)["home_revision"], first)


class Poke:
    pass


def platform_event(post_type, components=(), sender="10001", own="90001", text=""):
    return SimpleNamespace(
        message_obj=SimpleNamespace(raw_message={"post_type": post_type}),
        get_messages=lambda: list(components), get_sender_id=lambda: sender, get_self_id=lambda: own,
        get_message_str=lambda: text, get_extra=lambda key, default=None: default,
    )


class ReadingIsNotAnswering(unittest.TestCase):
    """He opened the chat (「对方正在输入」) and said nothing: her unanswered count must not go back to 0."""

    plugin = object.__new__(SimLifeWorldPlugin)

    def test_notices_are_not_replies(self):
        self.assertEqual(not_a_message(platform_event("notice")), "a platform notice")
        self.assertFalse(self.plugin._is_conversation_event(platform_event("notice")))
        self.assertEqual(not_a_message(platform_event("message_sent", text="在吗")), "her own message")
        self.assertEqual(not_a_message(platform_event("message", text="在吗", sender="90001")), "her own message")

    def test_real_contact_still_counts(self):
        self.assertEqual(not_a_message(platform_event("message", [object()], text="在吗")), "")
        self.assertEqual(not_a_message(platform_event("notice", [Poke()])), "")
        self.assertTrue(self.plugin._is_conversation_event(platform_event("message", [object()], text="在吗")))
        self.assertEqual(not_a_message(SimpleNamespace(get_extra=lambda key, default=None: default)), "")


if __name__ == "__main__":
    unittest.main()
