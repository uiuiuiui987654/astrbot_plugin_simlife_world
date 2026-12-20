"""Breaking a group's silence by commenting on the silence, every time, is a bot tic."""

import unittest

from astrbot_plugin_simlife_world.core.mixins.proactive import BREAK_SILENCE_NOTE, QUIET_TALK


class QuietTalk(unittest.TestCase):
    def test_real_lines_are_caught(self):
        for line in (
            "群里安静得跟断网了似的，你们是集体掉线了还是都在憋大招？",
            "这群里安静得跟停电了似的，你们是都在憋大招还是单纯没词了？",
            "群里这安静劲儿，是都忙着假装自己很忙吗",
            "群里静得跟停尸房似的，就没个活人出来喘口气？",
            "哟，群里这么安静，都在等我开麦呢？",
            "群里这么安静，都搁那儿装深沉呢？",
            "大上午的群里这么安静，都还没睡醒呢？",
            "群里安静得跟断网了似的，都哑巴了？",
        ):
            with self.subTest(line=line):
                self.assertTrue(QUIET_TALK.search(line))

    def test_ordinary_lines_pass(self):
        for line in (
            "困得眼睛都快睁不开了，谁来讲点刺激的给我醒醒神。",
            "一队缺奶全队遭殃，先拿霍霍试一遍吧",
            "大家都去哪玩过海边？",
        ):
            with self.subTest(line=line):
                self.assertIsNone(QUIET_TALK.search(line))

    def test_the_break_silence_prompt_forbids_it_too(self):
        self.assertIn("别去评论群里安静", BREAK_SILENCE_NOTE)


class Topic(unittest.TestCase):
    def test_she_brings_something_real_and_only_once(self):
        import json
        import tempfile
        from datetime import date, datetime
        from pathlib import Path
        from types import SimpleNamespace

        from astrbot_plugin_simlife_world.core import life_memory
        from astrbot_plugin_simlife_world.core.interaction import is_repetitive
        from astrbot_plugin_simlife_world.main import SimLifeWorldPlugin

        with tempfile.TemporaryDirectory() as tmp:
            day = date(2026, 11, 11)
            events = {"personas": {"p": {"2026-11-11": {"date": "2026-11-11", "title": "晚霞", "summary": "傍晚的云烧成橘红色，站在窗边看了很久。"}}}}
            (Path(tmp) / "world_events.json").write_text(json.dumps(events, ensure_ascii=False), encoding="utf-8")
            life_memory.remember(Path(tmp), "p", day, "11:35", "encounter", "骑单车去美术馆时，看到有人在钓鱼，桶里一条都没有", key="encounter:11:15")
            plugin = object.__new__(SimLifeWorldPlugin)
            plugin.data_dir = Path(tmp)
            plugin.interactions = SimpleNamespace(is_repetitive=is_repetitive)
            noon = datetime(2026, 11, 11, 12, 0)
            # the sunset is only told from the evening on (audit2 nat-proactive#B3)
            topics = {plugin._group_topic("p", noon.replace(hour=hour), []) for hour in (17, 18)}
            self.assertEqual(topics, {"傍晚的云烧成橘红色，站在窗边看了很久。", "看到有人在钓鱼，桶里一条都没有"})
            for topic in topics:
                life_memory.mark_shared(Path(tmp), "p", day, plugin.group_topic_key(topic))
            self.assertEqual(plugin._group_topic("p", noon, []), "")


if __name__ == "__main__":
    unittest.main()
