"""Her diary is written in her words, and the books she reads in her schedule move forward."""

import asyncio
import json
import tempfile
import unittest
from datetime import date, datetime
from pathlib import Path
from types import SimpleNamespace

from astrbot_plugin_simlife_world.core import books, diary_voice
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
    def write(self, reply, config=None):
        from astrbot_plugin_simlife_world.main import SimLifeWorldPlugin

        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        plugin = object.__new__(SimLifeWorldPlugin)
        plugin.data_dir = Path(self.tmp.name)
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


if __name__ == "__main__":
    unittest.main()
