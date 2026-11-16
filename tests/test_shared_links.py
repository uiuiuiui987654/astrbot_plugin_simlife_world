"""She goes by the title of a link he shares and never claims she watched it."""

import unittest

from astrbot_plugin_simlife_world.core.shared_links import link_note, shared_link

REAL = "【20mm反坦克步枪VS龙卷风避难所，能挡住吗？ | Kentucky Ballistics-哔哩哔哩】 https://b23.tv/FsFIc1w"


class Links(unittest.TestCase):
    def test_a_real_bilibili_card(self):
        link = shared_link(REAL)
        self.assertEqual(link["site"], "B站")
        self.assertEqual(link["title"], "20mm反坦克步枪VS龙卷风避难所，能挡住吗？")
        self.assertEqual(link["by"], "Kentucky Ballistics")
        self.assertEqual(link["url"], "https://b23.tv/FsFIc1w")
        note = link_note(REAL)
        self.assertIn("「20mm反坦克步枪VS龙卷风避难所，能挡住吗？」", note)
        self.assertIn("打不开链接", note)

    def test_title_written_before_a_bare_link(self):
        link = shared_link("这个猫好好笑 https://v.douyin.com/abc/")
        self.assertEqual((link["site"], link["title"]), ("抖音", "这个猫好好笑"))

    def test_a_bare_link(self):
        self.assertIn("看不出是什么", link_note("https://example.com/x"))

    def test_no_link(self):
        self.assertIsNone(shared_link("今天好累"))
        self.assertEqual(link_note("今天好累"), "")


if __name__ == "__main__":
    unittest.main()
