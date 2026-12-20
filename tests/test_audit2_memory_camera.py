"""Audit 2 regressions: memories, reports, books, affection, and the camera."""

import asyncio
import base64
import json
import tempfile
import unittest
import unittest.mock
from datetime import date, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock

from astrbot_plugin_simlife_world.core import (
    affection,
    books,
    camera_events,
    camera_outfit,
    camera_photo,
    camera_prompt,
    diary,
    garage,
    item_effects,
    life_memory,
    models,
    money,
    on_this_day,
    our_timeline,
    view_state,
    weekly,
    weekly_note,
)
from astrbot_plugin_simlife_world.core.mixins import life_events as life_events_module
from astrbot_plugin_simlife_world.core.mixins.life_events import LifeEventsMixin
from astrbot_plugin_simlife_world.core.mixins.personal_network import PersonalNetworkMixin
from astrbot_plugin_simlife_world.core.models import DailyPlan, TimelineItem, Weather
from tests.fixtures import life_timeline, outfit_payload


class TmpCase(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self._tmp.name)

    def tearDown(self):
        self._tmp.cleanup()

    def seed_events(self, days: dict[str, str], mood: int = 0):
        entries = {day: {"date": day, "title": summary[:4], "summary": summary, "mood": mood} for day, summary in days.items()}
        (self.dir / "world_events.json").write_text(
            json.dumps({"personas": {"p": entries}}, ensure_ascii=False), encoding="utf-8"
        )


# ---------------------------------------------------------------- memory-world#1


class VoicedDiaryKeepsTheSmallEvent(TmpCase):
    def test_on_this_day_reads_the_event_store(self):
        day = date(2026, 11, 22)
        self.seed_events({day.isoformat(): "阳台的绿植冒出一片新叶"})
        diary.add_entry(self.dir, "p", day.isoformat(), "11 月 22 日", "下午窝在书房看书。\n收支：0", source="auto", now=datetime(2026, 11, 23, 0, 5))
        self.assertTrue(on_this_day.archive_day(self.dir, "p", day))
        self.assertEqual(on_this_day._hers(self.dir, "p", day.isoformat()), ["阳台的绿植冒出一片新叶"])

    def test_legacy_diary_line_is_not_doubled(self):
        day = date(2026, 11, 22)
        self.seed_events({day.isoformat(): "阳台的绿植冒出一片新叶"})
        diary.add_entry(self.dir, "p", day.isoformat(), "小结", "主题：宅家日\n今天的小事：阳台的绿植冒出一片新叶", source="auto", now=datetime(2026, 11, 23))
        self.assertEqual(on_this_day._hers(self.dir, "p", day.isoformat()), ["阳台的绿植冒出一片新叶"])

    def test_weekly_note_gets_each_days_event(self):
        sunday = datetime(2026, 11, 22, 20, 30)
        days = {"2026-11-17": "楼下开了一家面馆", "2026-11-19": "快递放错了柜子", "2026-11-21": "猫打翻了水杯"}
        self.seed_events(days)
        for day in days:
            diary.add_entry(self.dir, "p", day, "日记", "今天过得挺平静的。", source="auto", now=datetime.fromisoformat(day + "T23:00"))
        lines = weekly_note.facts(self.dir, "p", sunday)
        for day, summary in days.items():
            self.assertIn(f"{day[5:]} {summary}", lines)


# ---------------------------------------------------------------- memory-world#2


class MealBlocks(TmpCase):
    def plan(self, rows):
        items = tuple(
            TimelineItem.from_dict({"id": f"t{i}", "start": s, "end": e, "activity": a, "location": "公司食堂", "state": "available", "availability": "normal"})
            for i, (s, e, a) in enumerate(rows)
        )
        weather = Weather.from_dict({"condition": "晴朗", "temperature_low": 12, "temperature_high": 18})
        return SimpleNamespace(date="2026-11-10", timeline=items, weather=weather, persona_id="p")

    def setUp(self):
        super().setUp()
        (self.dir / "food_state.json").write_text(
            json.dumps({"log": [{"date": "2026-11-10", "persona_id": "p", "meal": "午餐", "dish": "牛肉饭", "source": "out"}]}, ensure_ascii=False),
            encoding="utf-8",
        )

    def test_worded_meal_blocks_keep_the_logged_meal(self):
        for activity in ("在公司食堂吃午饭", "和同事一起吃午饭", "午饭：牛肉饭", "在家吃午餐", "吃午饭"):
            with self.subTest(activity=activity):
                meals = life_memory._meals(self.dir, "p", "2026-11-10", self.plan([("12:00", "13:00", activity)]))
                self.assertEqual(len(meals), 1)
                self.assertTrue(meals[0]["text"].startswith("午餐吃了牛肉饭"))
                self.assertEqual(meals[0]["time"], "12:00")

    def test_cooking_and_after_meal_blocks_are_not_the_meal(self):
        meals = life_memory._meals(self.dir, "p", "2026-11-10", self.plan([("11:00", "12:00", "做午饭"), ("12:00", "12:30", "吃午饭")]))
        self.assertEqual(meals[0]["time"], "12:00")
        self.assertFalse(life_memory._is_meal_block("午饭后散步", life_memory.MEAL_WORDS["午餐"]))
        self.assertFalse(life_memory._is_meal_block("做午饭番茄炒蛋", life_memory.MEAL_WORDS["午餐"]))
        self.assertEqual(life_memory._meals(self.dir, "p", "2026-11-10", self.plan([("13:00", "14:00", "午饭后散步")])), [])


# ---------------------------------------------------------------- memory-world#3 / #8


class AffectionOverThePeriod(TmpCase):
    def chat(self, days: int, end: datetime):
        for back in range(days):
            day = end - timedelta(days=back)
            for minute in range(8):
                affection.note_chat(self.dir, "p", "今天过得怎么样呀", now=day.replace(minute=minute))

    def test_week_and_month_count_every_point(self):
        end = datetime(2026, 11, 22, 20, 0)
        self.chat(30, end)
        self.assertEqual(affection.snapshot(self.dir, "p", now=end)["score"], 240)
        self.assertEqual(weekly.build(self.dir, "p", now=end, days=7)["affection_gained"], 56)
        self.assertEqual(weekly.build(self.dir, "p", now=end, days=30)["affection_gained"], 240)
        previous = weekly.build(self.dir, "p", now=end - timedelta(days=7), days=7)
        self.assertEqual(previous["affection_gained"], 56)

    def test_hurt_lowers_the_gain(self):
        end = datetime(2026, 11, 22, 20, 0)
        self.chat(2, end)
        affection.note_chat(self.dir, "p", "你烦死了", hurt=True, now=end.replace(hour=21))
        self.assertEqual(weekly.build(self.dir, "p", now=end.replace(hour=22), days=7)["affection_gained"], 13)
        self.assertIn("本期 +13", weekly.format_report(weekly.build(self.dir, "p", now=end.replace(hour=22), days=7)))

    def test_old_events_without_a_ledger_still_count(self):
        state = {"personas": {"p": {"score": 10, "events": [{"at": "2026-11-20T10:00:00", "points": 10, "reason": "x"}]}}}
        (self.dir / "affection.json").write_text(json.dumps(state), encoding="utf-8")
        self.assertEqual(affection.gained_between(self.dir, "p", "2026-11-16", "2026-11-22"), 10)
        affection.add(self.dir, "p", 3, "y", now=datetime(2026, 11, 22, 9))
        self.assertEqual(affection.gained_between(self.dir, "p", "2026-11-16", "2026-11-22"), 13)

    def test_regaining_a_level_is_not_a_new_milestone(self):
        start = datetime(2026, 11, 1, 9)
        for back in range(6):
            affection.add(self.dir, "p", 20, "gift", now=start + timedelta(days=back))
        self.assertEqual(affection.snapshot(self.dir, "p")["score"], 120)
        for round_ in range(3):
            day = datetime(2026, 11, 10 + round_, 9)
            while affection.snapshot(self.dir, "p")["score"] >= 100:
                affection.note_chat(self.dir, "p", "滚", hurt=True, now=day)
            affection.note_chat(self.dir, "p", "谢谢你陪我", now=day.replace(hour=10))
            affection.note_chat(self.dir, "p", "今天吃了什么呀", now=day.replace(hour=11))
        self.assertEqual([m["level"] for m in affection.snapshot(self.dir, "p")["milestones"]], ["眼熟"])
        closer = [entry for entry in our_timeline.entries(self.dir, "p") if "眼熟" in str(entry)]
        self.assertEqual(len(closer), 1)


# ---------------------------------------------------------------- memory-world#4


class MoneyWindow(TmpCase):
    def test_report_says_when_old_transactions_are_gone(self):
        for day in range(1, 31):
            for hour in (9, 11, 14, 16):
                money.add(self.dir, "p", 100, "工作", kind="work", at=datetime(2026, 3, day, hour))
        # a wallet saved before the daily ledger existed only has its last 60 transactions
        path = self.dir / "money.json"
        content = json.loads(path.read_text(encoding="utf-8"))
        del content["wallets"]["p"]["daily_totals"]
        path.write_text(json.dumps(content), encoding="utf-8")
        report = weekly.build(self.dir, "p", now=datetime(2026, 3, 31, 23), days=31)
        self.assertEqual(report["money_from"], "2026-03-16")
        self.assertIn("只含 2026-03-16 起的记录", weekly.format_report(report))
        short = weekly.build(self.dir, "p", now=datetime(2026, 3, 31, 23), days=7)
        self.assertEqual(short["money_from"], "")
        self.assertEqual(short["income"], 2400.0)  # 03-25..03-30 still kept


# ---------------------------------------------------------------- memory-world#5 / #6 / #10 / #11


class Host(LifeEventsMixin):
    def __init__(self, data_dir, now, plan=None):
        self.data_dir = data_dir
        self.config = {"delivery_settings": {"diary_voice_enable": False}}
        self.storage = SimpleNamespace(get_plan=lambda day, persona: plan)
        self._now = lambda: now


PERSONA = SimpleNamespace(id="p", name="月月", prompt="你是月月。")


class CalendarReports(TmpCase):
    def spans(self, method, now):
        seen = []

        def fake_build(data_dir, persona, *, now=None, days=7):
            seen.append((now.date() - timedelta(days=days - 1), now.date(), days))
            return {"days": days, "start": "", "end": ""}

        with unittest.mock.patch.object(life_events_module.weekly, "build", fake_build), \
                unittest.mock.patch.object(life_events_module.weekly, "format_report", lambda report: "报告"):
            asyncio.run(getattr(Host(self.dir, now), method)(PERSONA, now))
        return seen[0]

    def test_monthly_covers_the_calendar_month(self):
        self.assertEqual(self.spans("_write_monthly_diary", datetime(2026, 4, 1, 0, 10)), (date(2026, 3, 1), date(2026, 3, 31), 31))
        self.assertEqual(self.spans("_write_monthly_diary", datetime(2026, 3, 1, 0, 10)), (date(2026, 2, 1), date(2026, 2, 28), 28))

    def test_yearly_covers_a_leap_year(self):
        self.assertEqual(self.spans("_write_yearly_diary", datetime(2029, 1, 1, 0, 10)), (date(2028, 1, 1), date(2028, 12, 31), 366))
        self.assertEqual(self.spans("_write_yearly_diary", datetime(2027, 1, 1, 0, 10))[2], 365)


class OldBookStillRead(TmpCase):
    def test_book_bought_before_ten_other_things_moves_on(self):
        book = next(item for item in books.load_books() if len(item.get("chapters") or []) >= 3)
        money.add_possession(self.dir, "p", {"id": book["id"], "name": book["title"], "book_id": book["id"]}, at=datetime(2026, 11, 1))
        for index in range(10):
            money.add_possession(self.dir, "p", {"id": f"cup{index}", "name": f"杯子{index}"}, at=datetime(2026, 11, 2))
        day = date(2026, 11, 11)
        plan = DailyPlan.from_dict({"date": day.isoformat(), "persona_id": "p", "theme": "文艺日", "mood": "平静",
                                    "outfit": outfit_payload(), "timeline": life_timeline(activity="在书房看书")})
        asyncio.run(Host(self.dir, datetime(2026, 11, 12, 0, 5), plan)._write_daily_diary(PERSONA, day))
        self.assertGreater(books.get_progress(self.dir, "p", book["id"])["chapter"], 0)
        summary = diary.list_entries(self.dir, "p")[-1]["summary"]
        self.assertIn(f"《{book['title']}》", summary)


class SwappedEventMood(TmpCase):
    PLAN = SimpleNamespace(has_schedule=True)

    def fit(self, swapped):
        host = Host(self.dir, datetime(2026, 2, 4, 7, 0))
        with unittest.mock.patch.object(life_events_module.world_events, "fit_to_plan", return_value=swapped):
            host._fit_world_event(PERSONA, date(2026, 2, 4), self.PLAN)
        payload = json.loads((self.dir / "item_effects.json").read_text(encoding="utf-8"))
        return payload["personas"]["p"]["active"]

    def test_zero_mood_original_gets_the_new_effect(self):
        active = self.fit({"fitted_from": "雾天", "title": "关东煮", "mood": 2})
        self.assertEqual([(entry["label"], entry["effects"]) for entry in active], [("今天的小事：关东煮", {"mood": 2.0})])

    def test_existing_effect_is_relabelled_not_doubled(self):
        item_effects.add(self.dir, "p", {"mood": -1}, label="今天的小事：快递放错柜", now=datetime(2026, 2, 4, 6, 0), ttl_minutes=720)
        active = self.fit({"fitted_from": "快递放错柜", "title": "关东煮", "mood": 2})
        self.assertEqual([entry["label"] for entry in active], ["今天的小事：关东煮"])


class GarageWording(TmpCase):
    def test_solo_trip_does_not_take_herself(self):
        start = datetime(2026, 11, 10, 9, 0)
        garage.start(self.dir, "p", "海边", "self", now=start, minutes=60)
        later = start + timedelta(hours=2)
        garage.snapshot(self.dir, "p", now=later)  # the car comes back on its own
        asyncio.run(Host(self.dir, later)._record_garage_returns(PERSONA, later))
        summary = diary.list_entries(self.dir, "p")[-1]["summary"]
        self.assertEqual(summary, "她自己开车去了海边，回来的时候心情很好。")

    def test_master_trip_keeps_its_wording(self):
        start = datetime(2026, 11, 10, 9, 0)
        garage.start(self.dir, "p", "海边", "master", now=start, minutes=60)
        later = start + timedelta(hours=2)
        garage.snapshot(self.dir, "p", now=later)  # the car comes back on its own
        asyncio.run(Host(self.dir, later)._record_garage_returns(PERSONA, later))
        self.assertTrue(diary.list_entries(self.dir, "p")[-1]["summary"].startswith("主人开车带她去了海边"))


# ---------------------------------------------------------------- memory-world#7


class ReadingTheSameBook(TmpCase):
    def test_context_follows_the_book_in_progress(self):
        first, second = [item for item in books.load_books() if len(item.get("chapters") or []) >= 4][:2]
        owned = [{"book_id": first["id"]}, {"book_id": second["id"]}]
        books.record_reading(self.dir, "p", second["id"], 1, len(second["chapters"]))
        plan = {"timeline": [{"activity": "窝在沙发看书", "start": "20:00", "end": "21:20"}]}
        read = books.advance_from_schedule(self.dir, "p", plan, [first, second])
        self.assertEqual(read["title"], second["title"])
        text = books.reading_context("看书", owned, data_dir=self.dir, persona="p")
        self.assertIn(f"《{second['title']}》", text)
        self.assertIn(f"已读到第 {read['to']} 章", text)
        self.assertNotIn(f"《{first['title']}》", text)

    def test_finished_first_book_is_not_the_current_one(self):
        first, second = [item for item in books.load_books() if len(item.get("chapters") or []) >= 4][:2]
        books.record_reading(self.dir, "p", first["id"], len(first["chapters"]), len(first["chapters"]))
        text = books.reading_context("看书", [{"book_id": first["id"]}, {"book_id": second["id"]}], data_dir=self.dir, persona="p")
        self.assertIn(f"《{second['title']}》", text)
        self.assertNotIn("这本已经读完了", text)


# ---------------------------------------------------------------- memory-world#9


class NetworkHost(PersonalNetworkMixin):
    def __init__(self, network, plans):
        self.network = network
        self.storage = SimpleNamespace(plans=plans)

    def _network_settings(self):
        return {"record_completed_events": True}

    def _personal_network_plugin(self):
        return self.network

    def _end_time(self, day, hhmm):
        return datetime.fromisoformat(f"{day}T{hhmm if hhmm != '24:00' else '23:59'}")


class NetworkRecordsWhilePlansChange(unittest.TestCase):
    def test_a_plan_added_during_the_await_does_not_break_the_loop(self):
        def item(item_id, start, end):
            return SimpleNamespace(id=item_id, start=start, end=end, activity="和林吃饭", location="餐厅", participant_ids=("person-1",))

        plan = SimpleNamespace(date="2026-07-28", persona_id="alice", status="ok", mood="warm",
                               timeline=[item("lunch", "11:00", "12:00"), item("dinner", "18:00", "19:00")])
        plans = {"2026-07-28::alice": plan}
        calls = []

        async def record(*args, **kwargs):
            calls.append(kwargs["source_key"])
            if len(calls) == 1:
                plans["2026-07-29::alice"] = SimpleNamespace(date="2026-07-29", persona_id="alice", status="ok", mood="", timeline=[])
            await asyncio.sleep(0)

        host = NetworkHost(SimpleNamespace(record_life_event_from_plugin=record), plans)
        asyncio.run(host._record_completed_personal_network_events("alice", datetime(2026, 7, 29, 1, 0)))
        self.assertEqual(calls, ["2026-07-28:lunch", "2026-07-28:dinner"])


# ---------------------------------------------------------------- camera


def camera_state(activity, location, *, scene="", kind=None, at="10:30"):
    now = view_state.compact_item({"location": location, "activity": activity, "start": "10:00", "end": "11:00"}) if kind is None else {
        "activity": activity, "location": location, "kind": kind, "room": "", "scene": scene, "state": "",
    }
    if scene:
        now = {**now, "scene": scene}
    return {"now": now, "now_time": at, "weather": {"condition": "多云", "description": "云量较多，光线柔和"},
            "appearance": {"description": "今天的穿搭"}, "outfit": {"items": []}}


class CameraWeather(unittest.TestCase):
    def test_every_weather_kind_reaches_the_prompt(self):
        expected = {"晴朗": "clear sky", "多云": "partly cloudy", "阴天": "overcast", "小雨": "light rain",
                    "雷阵雨": "light rain", "微风": "gentle breeze", "大风": "windy"}
        for condition, (_, _, note) in models.WEATHER_KINDS.items():
            with self.subTest(condition=condition):
                result = camera_prompt._english_weather({"weather": {"condition": condition, "description": note}, "now_time": "10:30"})
                if condition in expected:
                    self.assertEqual(result, expected[condition])
                self.assertNotEqual(result, "calm weather")


class CameraRides(unittest.TestCase):
    def prompt(self, activity, location, scene):
        return camera_prompt.build_prompt(camera_state(activity, location, scene=scene, kind="transit"), target="character", style_prompt="STYLE")[0]

    def test_riding_is_not_walking(self):
        for activity, location in (("坐地铁去公司的路上刷手机", "地铁上"), ("通勤路上在公交上听播客", "公交车上"), ("坐公交回家", "路上")):
            with self.subTest(activity=activity):
                text = self.prompt(activity, location, "transit")
                self.assertNotIn("walking", text)
                self.assertNotIn("sidewalk", text)
                self.assertTrue("sitting by the window" in text or "bus interior" in text, text)

    def test_walking_home_is_still_walking(self):
        text = camera_prompt.build_prompt(camera_state("步行回家", "路上", scene="transit", kind="outside"), target="character", style_prompt="STYLE")[0]
        self.assertIn("walking", text)
        self.assertIn("street", text)

    def test_vehicle_interior_is_not_banned_on_a_ride(self):
        async def run(state):
            with unittest.mock.patch.object(camera_photo, "_generate_via_proxy", AsyncMock(return_value="data:image/png;base64,AA==")):
                return await camera_photo.generate(SimpleNamespace(config={}), state, target=camera_photo.TARGET_CHARACTER)

        ride = asyncio.run(run(camera_state("坐公交回家", "路上", scene="transit", kind="transit")))
        self.assertNotIn("bus interior", ride["negative_prompt"])
        walk = asyncio.run(run(camera_state("步行回家", "路上", scene="transit", kind="transit")))
        self.assertIn("bus interior", walk["negative_prompt"])


class CameraHomeAndPose(unittest.TestCase):
    def test_station_entrance_is_not_home(self):
        state = camera_state("在地铁站门口等朋友", "地铁站门口")
        self.assertEqual(state["now"]["kind"], "transit")
        self.assertFalse(camera_prompt._at_home(state))
        text = camera_prompt.build_prompt(state, target="character", style_prompt="STYLE")[0]
        for word in ("indoor slippers", "entryway", "lived-in and cozy"):
            self.assertNotIn(word, text)
        self.assertTrue(camera_prompt._at_home({"now": {"room": "客厅"}}))

    def test_pose_hint_for_a_raw_snapshot(self):
        snapshot = {"current": {"activity": "窝在沙发上看书", "location": "一楼·客厅", "state": "available"}}
        self.assertIn("sofa", camera_prompt.pose_hint_for_snapshot(snapshot))
        self.assertIn("sofa", camera_prompt.pose_hint_for_snapshot({**snapshot, "ok": True}))
        self.assertEqual(camera_prompt.pose_hint_for_snapshot({**snapshot, "ok": False}), "")

    def test_dawn_gets_a_daylight_guard(self):
        for at in ("05:00", "05:30", "05:59"):
            self.assertIn("harsh midday sun", camera_prompt._time_negative_prompt({"now_time": at}, "base"))
        self.assertEqual(camera_prompt._time_negative_prompt({"now_time": "04:30"}, "base"), "base")
        self.assertNotIn("midday", camera_prompt._time_negative_prompt({"now_time": "12:00"}, "base"))


class CameraOutfit(unittest.TestCase):
    def tags(self, *bottoms):
        items = [{"category": "top", "name": "白色针织衫"}] + [{"category": "bottom", "name": name} for name in bottoms]
        return camera_outfit.outfit_tags({"outfit": {"items": items}}, at_home=False)

    def test_skirt_with_a_lining_is_drawn(self):
        self.assertIn("light purple pleated skirt", self.tags("浅紫带内衬百褶短裙"))
        self.assertTrue(any("miniskirt" in tag for tag in self.tags("牛仔短裙（内衬安全裤）")))

    def test_a_separate_underlayer_is_still_hidden(self):
        tags = self.tags("浅紫百褶短裙", "黑色安全裤")
        self.assertEqual(tags, ["white knit sweater", "light purple pleated skirt"])
        self.assertFalse(camera_outfit.wears_pants(tags))


class CameraLocalFiles(TmpCase):
    def test_only_real_images_are_read_from_disk(self):
        secret = self.dir / "secret.txt"
        secret.write_bytes(b"SECRET_TOKEN=abc")
        self.assertEqual(asyncio.run(camera_photo._materialize_image(str(secret))), "")
        disguised = self.dir / "secret.png"
        disguised.write_bytes(b"SECRET_TOKEN=abc")
        self.assertEqual(asyncio.run(camera_photo._materialize_image(str(disguised))), "")
        png = self.dir / "photo"
        data = b"\x89PNG\r\n\x1a\n" + b"\x00" * 16
        png.write_bytes(data)
        self.assertEqual(asyncio.run(camera_photo._materialize_image(str(png))), "data:image/png;base64," + base64.b64encode(data).decode())


class CameraEvents(TmpCase):
    def test_older_photos_do_not_come_back_later(self):
        for hour in (10, 11, 12):
            camera_events.record(self.dir, "p", "room", f"photo{hour}", now=datetime(2026, 11, 10, hour))
        taken = camera_events.take_pending(self.dir, "p", now=datetime(2026, 11, 10, 12, 5), limit=2)
        self.assertEqual([item["caption"] for item in taken], ["photo11", "photo12"])
        self.assertEqual([item["ago_minutes"] for item in taken], [65, 5])
        self.assertEqual(camera_events.take_pending(self.dir, "p", now=datetime(2026, 11, 10, 12, 10)), [])
        self.assertEqual(camera_events.peek(self.dir, "p"), [])


if __name__ == "__main__":
    unittest.main()
