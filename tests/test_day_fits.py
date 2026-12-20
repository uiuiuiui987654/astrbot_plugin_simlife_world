"""The day's small event fits her schedule; meals keep their real time; little scenes don't repeat daily."""

import json
import tempfile
import unittest
import unittest.mock
from datetime import date
from pathlib import Path
from types import SimpleNamespace

from astrbot_plugin_simlife_world.core import encounters, life_memory, world_events

# 2026-11-11 as she lived it: cycled to an art gallery, 麻辣烫 at the canteen, rain-free
GALLERY_DAY = {
    "weather": {"condition": "凉爽", "description": "天气凉爽，体感舒适"},
    "timeline": [
        {"start": "10:05", "end": "10:30", "activity": "下楼做小米粥配咸鸭蛋", "location": "一楼·厨房"},
        {"start": "10:30", "end": "10:55", "activity": "吃小米粥配咸鸭蛋，顺手翻两页食谱书", "location": "一楼·餐厅"},
        {"start": "11:15", "end": "11:35", "activity": "骑单车去美术馆", "location": "路上", "state": "transit"},
        {"start": "11:35", "end": "12:15", "activity": "在美术馆看展", "location": "美术馆"},
        {"start": "12:30", "end": "13:10", "activity": "在食堂吃麻辣烫", "location": "食堂"},
        {"start": "13:10", "end": "13:30", "activity": "骑单车回家", "location": "路上", "state": "transit"},
    ],
}
HOME_DAY = {"timeline": [{"start": "09:00", "end": "22:00", "activity": "在家看书画画", "location": "一楼·客厅"}]}


class Fits(unittest.TestCase):
    def test_events_that_need_somewhere_she_did_not_go(self):
        self.assertFalse(world_events.fits("图书馆靠窗的位置空着，坐下就不想起来。", GALLERY_DAY))
        self.assertFalse(world_events.fits("公交晚点了十分钟，站台上有人分了你半把伞。", GALLERY_DAY))
        self.assertFalse(world_events.fits("出门没带伞，在便利店门口等雨停。", GALLERY_DAY))  # no rain
        self.assertTrue(world_events.fits("扫到一辆很好骑的共享单车，链条不响。", GALLERY_DAY))
        self.assertFalse(world_events.fits("路边有人卖花，收摊前还剩最后一束。", HOME_DAY))
        self.assertTrue(world_events.fits("窗台上的花开了第一朵。", HOME_DAY))

    def test_swapped_after_the_schedule_is_made(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "world_events.json"
            entry = {"date": "2026-11-11", "title": "图书馆的窗边", "summary": "图书馆靠窗的位置空着，坐下就不想起来。", "mood": 1}
            path.write_text(json.dumps({"personas": {"p": {"2026-11-11": entry}}}, ensure_ascii=False), encoding="utf-8")
            swapped = world_events.fit_to_plan(Path(tmp), "p", "2026-11-11", GALLERY_DAY)
            self.assertTrue(world_events.fits(swapped["summary"], GALLERY_DAY))
            self.assertEqual(world_events.recent(Path(tmp), "p", "2026-11-11")["title"], swapped["title"])
            self.assertIsNone(world_events.fit_to_plan(Path(tmp), "p", "2026-11-11", GALLERY_DAY))

    def test_the_mood_effect_follows_the_swap(self):
        from astrbot_plugin_simlife_world.core import item_effects

        with tempfile.TemporaryDirectory() as tmp:
            item_effects.add(Path(tmp), "p", {"mood": 1}, label="今天的小事：图书馆的窗边")
            self.assertTrue(item_effects.relabel(Path(tmp), "p", "今天的小事：图书馆的窗边", "今天的小事：晚霞", {"mood": 2}))
            active = json.loads((Path(tmp) / "item_effects.json").read_text(encoding="utf-8"))["personas"]["p"]["active"]
            self.assertEqual((active[0]["label"], active[0]["effects"]), ("今天的小事：晚霞", {"mood": 2.0}))
            self.assertFalse(item_effects.relabel(Path(tmp), "p", "没有这个", "x", {"mood": 1}))


class Memory(unittest.TestCase):
    def test_breakfast_keeps_the_time_she_ate(self):
        with tempfile.TemporaryDirectory() as tmp:
            log = {"log": [{"date": "2026-11-11", "persona_id": "p", "meal": "早餐", "dish": "小米粥配咸鸭蛋", "source": "home"}]}
            (Path(tmp) / "food_state.json").write_text(json.dumps(log, ensure_ascii=False), encoding="utf-8")
            plan = SimpleNamespace(timeline=[SimpleNamespace(**{"state": "", **item}) for item in GALLERY_DAY["timeline"]], weather=None)
            meals = life_memory._meals(Path(tmp), "p", "2026-11-11", plan)
            self.assertEqual(meals[0]["time"], "10:30")

    def test_the_same_scene_does_not_come_back_the_next_days(self):
        with tempfile.TemporaryDirectory() as tmp, unittest.mock.patch.object(encounters, "CHANCE", 1.0):
            seen = []
            for offset in range(4):
                day = date(2026, 11, 10 + offset)
                ride = [SimpleNamespace(state="transit", start="13:10", end="13:30", activity="骑单车回家", location="路上")]
                items = life_memory.sync_day(Path(tmp), "p", day, SimpleNamespace(timeline=ride, weather=None))
                seen += [item["text"] for item in items if item["kind"] == "encounter"]
            scenes = [text.split("时，", 1)[1] for text in seen]
            self.assertEqual(len(scenes), 4)
            self.assertEqual(len(set(scenes)), 4)

    def test_groceries_count_once_she_has_bought_them(self):
        from datetime import datetime

        timeline = GALLERY_DAY["timeline"] + [
            {"start": "17:05", "end": "17:25", "activity": "步行去超市补点腊肠和玉米", "location": "路上"},
            {"start": "17:25", "end": "17:50", "activity": "在超市挑腊肠和玉米，顺便看看可颂", "location": "超市"},
        ]
        plan = SimpleNamespace(timeline=[SimpleNamespace(**{"state": "", **item}) for item in timeline], weather=None)
        state = {"shopping": [{"date": "2026-11-11", "persona_id": "p", "scene": "路上", "items": ["腊肠", "玉米"],
                               "activity": "步行去超市补点腊肠和玉米", "stock_at": "2026-11-11T17:50"}]}
        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / "food_state.json").write_text(json.dumps(state, ensure_ascii=False), encoding="utf-8")
            day = date(2026, 11, 11)
            # an entry written by the old code at midnight, without a time
            life_memory.remember(Path(tmp), "p", day, "", "shopping", "去路上买了腊肠、玉米", key="shopping:路上:腊肠、玉米")
            afternoon = life_memory.sync_day(Path(tmp), "p", day, plan, now=datetime(2026, 11, 11, 14, 30))
            self.assertFalse([item for item in afternoon if item["kind"] == "shopping"])
            evening = life_memory.sync_day(Path(tmp), "p", day, plan, now=datetime(2026, 11, 11, 18, 30))
            bought = [item for item in evening if item["kind"] == "shopping"]
            self.assertEqual([(item["time"], item["text"]) for item in bought], [("17:50", "去超市买了腊肠、玉米")])


if __name__ == "__main__":
    unittest.main()
