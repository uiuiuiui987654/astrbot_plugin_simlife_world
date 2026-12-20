"""Her name in labels comes from the settings or the persona, never a built-in character's."""

import unittest

from astrbot_plugin_simlife_world.core import her_name
from astrbot_plugin_simlife_world.core.mixins.common import _requested_gift_label
from astrbot_plugin_simlife_world.core.persona import PersonaContext


class HerName(unittest.TestCase):
    def setUp(self):
        her_name.configure(None)
        her_name._from_persona = ""

    def tearDown(self):
        her_name.configure(None)
        her_name._from_persona = ""

    def test_read_from_the_persona(self):
        self.assertEqual(her_name.from_prompt("你叫小雨，是一个画画的女孩。"), "小雨")
        self.assertEqual(her_name.from_prompt("你叫「阿紫」，住在海边"), "阿紫")
        self.assertEqual(her_name.from_prompt("你的名字是 Lily。"), "Lily")
        self.assertEqual(her_name.from_prompt("You are a helpful assistant."), "")

    def test_order_setting_persona_fallback(self):
        self.assertEqual(her_name.get(), "她")
        PersonaContext("p", "你叫小雨，喜欢画画。")
        self.assertEqual(her_name.get(), "小雨")
        her_name.configure({"character_settings": {"display_name": "阿紫"}})
        self.assertEqual(her_name.get(), "阿紫")

    def test_panel_buttons_use_it(self):
        PersonaContext("p", "你叫小雨。")
        self.assertEqual(_requested_gift_label("帮我拿条浴巾", ["浴巾"]), "把浴巾递给小雨")


if __name__ == "__main__":
    unittest.main()
