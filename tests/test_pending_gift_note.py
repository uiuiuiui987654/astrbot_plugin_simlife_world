"""She hears about a promised gift the way she would at home, not as a panel button."""

import unittest

from astrbot_plugin_simlife_world.core.human_style import HUMAN_CHAT_RULE
from astrbot_plugin_simlife_world.core.mixins.common import pending_gift_note


class PendingGift(unittest.TestCase):
    def test_names_the_thing_without_panel_words(self):
        note = pending_gift_note([{"label": "把奶茶递给月月"}, {"label": "把东西递给月月"}])
        self.assertIn("奶茶", note)
        for word in ("按钮", "点一下", "递给月月"):
            self.assertNotIn(word, note.split("不要说")[0])

    def test_unknown_thing(self):
        self.assertIn("要给你东西", pending_gift_note([{"label": "把东西递给月月"}]))

    def test_financial_requests_are_not_promised_gifts(self):
        finance = [
            {"kind": "money", "label": "给她一点钱"},
            {"kind": "wish", "label": "实现她的愿望：台灯"},
        ]
        self.assertEqual(pending_gift_note(finance), "")
        note = pending_gift_note(finance + [{"label": "把奶茶递给她"}])
        self.assertIn("奶茶", note)
        self.assertNotIn("台灯", note)
        self.assertNotIn("一点钱", note)

    def test_chat_rule_keeps_the_panel_out_of_the_conversation(self):
        self.assertIn("观察窗", HUMAN_CHAT_RULE)
        self.assertIn("不要提", HUMAN_CHAT_RULE)


if __name__ == "__main__":
    unittest.main()
