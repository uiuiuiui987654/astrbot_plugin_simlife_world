"""The copy guard must identify the character, not the user who speaks first."""

import unittest

from astrbot_plugin_simlife_world.core import example_copy


PAIRS = """主人：今天上班真的好累啊。
小雨：先歇一会儿，今晚我陪你。
主人：中午吃什么比较好呢。
小雨：吃碗热汤面吧，我也想吃了。
主人：明天要面试有点紧张。
小雨：准备了这么久，相信自己呀。
"""


class ExampleSpeakers(unittest.TestCase):
    def test_balanced_dialogue_finds_the_character_even_when_user_speaks_first(self):
        for intro in ("你叫小雨。\n", ""):
            with self.subTest(intro=intro):
                lines = example_copy.example_lines(intro + PAIRS)
                self.assertIn("先歇一会儿，今晚我陪你。", lines)
                self.assertNotIn("今天上班真的好累啊。", lines)
                self.assertTrue(example_copy.copied("准备了这么久，相信自己呀。", lines))
                self.assertFalse(example_copy.copied("明天要面试有点紧张。", lines))

    def test_declared_character_works_with_one_example_and_user_followups(self):
        prompt = "你的名字是小雨。\n主人：今天上班真的好累啊。\n小雨：先歇一会儿，今晚我陪你。\n"
        for suffix in ("", "主人：好的我知道了谢谢。\n主人：你也记得早点休息。\n"):
            with self.subTest(suffix=suffix):
                self.assertEqual(example_copy.example_lines(prompt + suffix), ["先歇一会儿，今晚我陪你。"])

    def test_ambiguous_multi_speaker_examples_are_not_guessed(self):
        prompt = "甲：今晚我们一起散步吧。\n乙：昨天刚看完那本书了。\n丙：今天外面天气真不错。\n" * 3
        self.assertEqual(example_copy.example_lines(prompt), [])

    def test_plain_persona_without_dialogue_has_no_examples(self):
        self.assertEqual(example_copy.example_lines("你叫小雨。你喜欢看书。"), [])
