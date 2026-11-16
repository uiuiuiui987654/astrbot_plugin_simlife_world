"""Chatting with her on QQ brings you closer, slowly; harsh words cost a little."""

import tempfile
import unittest
from datetime import datetime, timedelta
from pathlib import Path

from astrbot_plugin_simlife_world.core import affection

DAY = datetime(2026, 11, 10, 20, 0)


class ChatAffection(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.dir = Path(self.tmp.name)

    def score(self):
        return affection.snapshot(self.dir, "p", now=DAY)["score"]

    def test_real_chat_counts_idle_replies_do_not(self):
        self.assertEqual(affection.note_chat(self.dir, "p", "这不今天忙 忘记关心你了", now=DAY), 1)
        self.assertEqual(affection.note_chat(self.dir, "p", "嗯", now=DAY), 0)
        self.assertEqual(affection.note_chat(self.dir, "p", "行", now=DAY), 0)
        self.assertEqual(affection.note_chat(self.dir, "p", "早点休息，晚安", now=DAY), 2)
        self.assertEqual(self.score(), 3)

    def test_daily_cap_and_growth_over_days(self):
        for _ in range(20):
            affection.note_chat(self.dir, "p", "今天下班好累啊", now=DAY)
        self.assertEqual(self.score(), affection.CHAT_DAILY_CAP)
        for offset in range(1, 14):
            for _ in range(10):
                affection.note_chat(self.dir, "p", "今天下班好累啊", now=DAY + timedelta(days=offset))
        # two weeks of daily chats: 陌生 → 眼熟 (a month to 熟悉)
        self.assertEqual(affection.snapshot(self.dir, "p", now=DAY + timedelta(days=14))["level"], "眼熟")

    def test_harsh_words_cost_a_little(self):
        affection.note_chat(self.dir, "p", "今天下班好累啊", now=DAY)
        affection.note_chat(self.dir, "p", "早点休息，晚安", now=DAY)
        self.assertEqual(affection.note_chat(self.dir, "p", "烦不烦啊", hurt=True, now=DAY), -3)
        self.assertEqual(self.score(), 0)


if __name__ == "__main__":
    unittest.main()
