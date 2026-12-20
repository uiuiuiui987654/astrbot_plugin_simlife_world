"""Offline text regressions: cleanup must keep usable links and factual labels."""

import unittest

from astrbot_plugin_simlife_world.core.reply_rhythm import drop_meta, strip_speaker_label
from tests.test_reply_tidy_hook import send


class ReplyLiterals(unittest.TestCase):
    def test_links_and_windows_paths_are_not_names(self):
        for value in (
            "https://example.invalid/path?q=a:b", "http://example.invalid", "ftp://example.invalid/file",
            "mailto:test@example.invalid", "tel:+886123456789", "data:text/plain;base64,SGk=",
            "file:///C:/Temp/note.txt", "custom://host/path", r"C:\Temp\note.txt", "D:/notes/today.txt",
        ):
            with self.subTest(value=value):
                self.assertEqual(strip_speaker_label(value), value)

    def test_factual_labels_are_preserved(self):
        for value in ("余额：100元", "时间：15:30", "日期：明天", "链接：https://example.invalid",
                      "地址：楼下咖啡店", "邮箱：test@example.invalid", "早餐：豆浆", "名称：小屋", "URL: https://example.invalid"):
            with self.subTest(value=value):
                self.assertEqual(strip_speaker_label(value), value)

    def test_speaker_is_still_removed_before_a_link(self):
        value = "小雨：https://example.invalid"
        cleaned = strip_speaker_label(value)
        self.assertEqual(cleaned, "https://example.invalid")
        self.assertEqual(strip_speaker_label(cleaned), cleaned)

    def test_meta_keywords_inside_links_are_not_commentary(self):
        for value in ("https://example.invalid/availability", "地址：https://example.invalid/?state=blocked",
                      "[说明](https://example.invalid/角色扮演)", r"C:\Temp\availability.txt"):
            with self.subTest(value=value):
                self.assertEqual(drop_meta(value), value)

    def test_meta_prose_is_removed_but_following_link_survives(self):
        value = "作为一个AI助手。https://example.invalid/availability?state=blocked"
        self.assertEqual(drop_meta(value), "https://example.invalid/availability?state=blocked")

    def test_private_reply_hook_preserves_links_and_labels(self):
        for value in ("https://example.invalid", "https://example.invalid/availability?state=blocked",
                      "余额：100元", "时间：15:30", r"C:\Temp\note.txt"):
            with self.subTest(value=value):
                self.assertEqual(send(value, "把信息发给我"), value)
