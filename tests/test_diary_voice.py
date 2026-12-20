"""Her diary is written in her words, and the books she reads in her schedule move forward."""

import asyncio
import json
import tempfile
import unittest
from datetime import date, datetime
from pathlib import Path
from types import SimpleNamespace

from astrbot_plugin_simlife_world.core import affection, books, diary, diary_voice, encounters, life_memory, world_events
from astrbot_plugin_simlife_world.core.models import DailyPlan
from tests.fixtures import life_timeline, outfit_payload

DAY = date(2026, 11, 11)


def plan(activity="在书房看书，接着读《潮汐来信》"):
    return DailyPlan.from_dict(
        {"date": DAY.isoformat(), "persona_id": "p", "theme": "文艺日", "mood": "平静",
         "outfit": outfit_payload(), "timeline": life_timeline(activity=activity)}
    )


class Reading(unittest.TestCase):
    def test_minutes_and_chapters(self):
        timeline = {"timeline": [
            {"activity": "翻几页睡前读物", "start": "21:00", "end": "21:40"},
            {"activity": "在书店挑书", "start": "11:00", "end": "12:00"},
        ]}
        self.assertEqual(books.reading_minutes(timeline), 40)
        self.assertEqual([books.chapters_for(m) for m in (10, 20, 40, 90, 400)], [0, 1, 1, 2, 3])

    def test_her_book_moves_on(self):
        with tempfile.TemporaryDirectory() as tmp:
            book = books.find_book("book_tide_light")
            self.assertTrue(book and book.get("chapters"))
            books.record_reading(Path(tmp), "p", book["id"], 4, len(book["chapters"]))
            read = books.advance_from_schedule(Path(tmp), "p", plan(), [book])
            self.assertEqual((read["from"], read["to"]), (4, 7))  # two long reading blocks, capped at 3
            no_reading = {"timeline": [{"activity": "在画室画画", "start": "14:00", "end": "17:00"}]}
            self.assertIsNone(books.advance_from_schedule(Path(tmp), "p", no_reading, [book]))


class Generator:
    def __init__(self, reply):
        self.reply, self.calls = reply, []

    async def complete(self, prompt, system_prompt, session_id):
        self.calls.append((prompt, session_id))
        if isinstance(self.reply, Exception):
            raise self.reply
        return self.reply


class Diary(unittest.TestCase):
    def write(self, reply, config=None, before=(), nickname=""):
        from astrbot_plugin_simlife_world.main import SimLifeWorldPlugin

        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        plugin = object.__new__(SimLifeWorldPlugin)
        plugin.data_dir = Path(self.tmp.name)
        for day, text in before:
            diary.add_entry(plugin.data_dir, "p", day, "那天", text, source="auto")
        if nickname:
            affection.set_nickname(plugin.data_dir, "p", nickname)
        plugin.config = config or {}
        plugin.plan_generator = Generator(reply)
        plugin.storage = SimpleNamespace(get_plan=lambda day, persona: plan())
        plugin._now = lambda: datetime(2026, 11, 12, 0, 0)
        persona = SimpleNamespace(id="p", prompt="你是月月，嘴硬心软。")
        asyncio.run(plugin._write_daily_diary(persona, DAY))
        entries = json.loads((plugin.data_dir / "diary.json").read_text(encoding="utf-8"))["personas"]["p"]["entries"]
        return entries[-1]["summary"], plugin.plan_generator.calls

    def test_written_in_her_words_with_facts_below(self):
        summary, calls = self.write("下午窝在书房看《潮汐来信》，看到灯塔那段鼻子一酸。晚饭随便对付了一口，他又在群里起哄。")
        self.assertTrue(summary.startswith("下午窝在书房"))
        self.assertNotIn("主题：", summary)
        prompt, session = calls[0]
        self.assertTrue(session.startswith("diary_p_2026-11-11"))
        self.assertIn("看书", prompt)
        self.assertIn("你是月月", prompt)

    def test_falls_back_to_the_facts(self):
        summary, _ = self.write(RuntimeError("no model"))
        self.assertTrue(summary.startswith("主题：文艺日"))
        summary, calls = self.write("写", {"delivery_settings": {"diary_voice_enable": False}})
        self.assertTrue(summary.startswith("主题："))
        self.assertEqual(calls, [])

    def test_clean(self):
        self.assertEqual(diary_voice.clean("日记：今天雨下了一整天，懒得出门。"), "今天雨下了一整天，懒得出门。")
        self.assertEqual(diary_voice.clean("好"), "")


EARLIER = (
    ("2026-11-08", "图书馆那本散文集今天翻完了。傍晚的云烧成一大片橘红色，老大那会儿还在睡呢。"),
    ("2026-11-09", "到家烤了盘饼干，形状歪歪扭扭的，倒是挺香，老大要是闻到肯定想尝一块。"),
    ("2026-11-10", "下午练琴把卡住那段拆开慢慢练，还是不太顺。老大今晚睡得沉不沉呢。"),
)


class NotEveryNightEndsOnHim(Diary):
    """Seven of twelve entries (12-06…12-17) closed with a line to him: 「老大今晚睡得沉不沉呢。」"""

    def test_the_last_sentence_is_what_counts(self):
        self.assertTrue(diary_voice.closes_on_him("晚上练琴。老大今晚要是还没睡，记得盖好被子。", ("老大",)))
        self.assertTrue(diary_voice.closes_on_him("晚上练琴。主人今晚睡得沉不沉呢"))
        self.assertFalse(diary_voice.closes_on_him("老大陪我去了书店。晚上练琴，有一小节认错了。", ("老大",)))
        self.assertFalse(diary_voice.closes_on_him("晚上练琴。老大今晚睡得沉不沉呢。"))  # 没告诉它「老大」是谁
        # the facts under the entry are not part of what she wrote
        self.assertFalse(diary_voice.closes_on_him("晚上练琴，有一小节认错了。\n\n主题：和主人出门", ("老大",)))

    def test_a_habit_is_two_of_the_last_three(self):
        texts = [text for _, text in EARLIER]
        self.assertTrue(diary_voice.closing_tic(texts, ("老大",)))
        self.assertFalse(diary_voice.closing_tic(texts[:1], ("老大",)))
        self.assertFalse(diary_voice.closing_tic([texts[0], "今天下雨。", "晚上煮了汤。"], ("老大",)))
        self.assertFalse(diary_voice.closing_tic([], ("老大",)))

    def test_a_musing_goes_and_something_that_happened_stays(self):
        musing = "今天风大得吓人。下午练琴，还是不太顺。老大今晚睡得沉不沉呢。"
        self.assertEqual(diary_voice.drop_closing(musing, ("老大",)), "今天风大得吓人。下午练琴，还是不太顺。")
        happened = "今天风大得吓人。下午练琴，还是不太顺。晚上老大开车带我去了商场。"
        self.assertEqual(diary_voice.drop_closing(happened, ("老大",)), happened)
        short = "下午练琴。老大今晚睡得沉不沉呢。"
        self.assertEqual(diary_voice.drop_closing(short, ("老大",)), short)  # 只剩一句就不成日记了
        plain = "今天风大得吓人。下午练琴。晚上煮了汤。"
        self.assertEqual(diary_voice.drop_closing(plain, ("老大",)), plain)

    def test_the_model_is_asked_only_when_it_has_become_a_habit(self):
        asked = diary_voice.prompt("你是月月", DAY, plan(), [], "", "晴", recent=[text for _, text in EARLIER], names=("老大",))
        self.assertIn("都是拿一句关于老大的话收尾的", asked)
        self.assertNotIn("收尾", diary_voice.prompt("你是月月", DAY, plan(), [], "", "晴", names=("老大",)))

    def test_tonight_she_stops_at_the_last_thing_that_happened(self):
        reply = "下午窝在书房看《潮汐来信》，看到灯塔那段鼻子一酸。晚饭随便对付了一口。老大今晚要是还没睡，记得盖好被子。"
        summary, calls = self.write(reply, before=EARLIER, nickname="老大")
        self.assertIn("收尾", calls[0][0])
        self.assertTrue(summary.split("\n\n")[0].endswith("晚饭随便对付了一口。"), summary)
        # without the habit nothing is cut
        summary, calls = self.write(reply, nickname="老大")
        self.assertNotIn("收尾", calls[0][0])
        self.assertIn("记得盖好被子", summary)


class OnTheWay(unittest.TestCase):
    """A winter of bus rides ran the pool dry: 12-12…12-15 repeated earlier scenes, 12-16 and 12-17 had none."""

    def test_a_cold_bus_ride_has_three_weeks_of_scenes(self):
        tags = encounters.context_tags("坐公交去菜市场", "路上", "阴", 12, 9, 2)
        self.assertEqual(tags, {"bus", "cold", "noon"})
        pool = {text for need, text in encounters.ENCOUNTERS if need <= tags}
        self.assertGreaterEqual(len(pool), 21)
        self.assertEqual(len({text for _, text in encounters.ENCOUNTERS}), len(encounters.ENCOUNTERS))

    def test_what_she_already_remembers_stays_word_for_word(self):
        timeline = (
            SimpleNamespace(start="12:00", end="12:30", activity="坐公交去菜市场", location="路上", state="transit"),
            SimpleNamespace(start="14:00", end="14:30", activity="坐公交回家", location="路上", state="transit"),
        )
        day = SimpleNamespace(timeline=timeline, weather=None)
        told = "坐公交去菜市场时，公交上有人把一只纸箱抱在腿上，里面一直有小鸡叫"
        with tempfile.TemporaryDirectory() as tmp:
            life_memory.remember(Path(tmp), "p", date(2026, 12, 18), "12:30", "encounter", told, key="encounter:12:00")
            items = life_memory.sync_day(Path(tmp), "p", date(2026, 12, 18), day)
            texts = [item["text"] for item in items if item.get("kind") == "encounter"]
            self.assertIn(told, texts)
            # the segment was rewritten: the old scene no longer belongs to it
            moved = SimpleNamespace(timeline=(SimpleNamespace(start="12:00", end="12:30", activity="骑车去书店", location="路上", state="transit"),), weather=None)
            items = life_memory.sync_day(Path(tmp), "p", date(2026, 12, 18), moved)
            self.assertNotIn(told, [item["text"] for item in items if item.get("key") == "encounter:12:00" and item["text"].startswith("骑车")])


class SmallThingsFitHerHouse(unittest.TestCase):
    def test_no_lift_no_stairwell_no_office(self):
        """12-07 「电梯里有人抱着花」, 12-18 「楼道灯坏了一盏，晚上上楼摸黑」 — she lives in a two-storey house."""
        text = json.dumps(world_events.EVENTS, ensure_ascii=False)
        for word in ("电梯", "楼道", "公司楼下"):
            self.assertNotIn(word, text, word)
        titles = [event[0] for event in world_events.EVENTS]
        self.assertEqual(len(titles), len(set(titles)))


if __name__ == "__main__":
    unittest.main()
