"""生成人格: the owner's wishes in, a persona in the plugin's outline out."""

import asyncio
import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock

from astrbot_plugin_simlife_world.core import persona_builder

GOOD = json.dumps({
    "intro": "你是一个嘴硬心软的插画师。",
    "to_owner": "- 嘴上嫌弃，事情认真办\n- 记得他的作息",
    "to_outsiders": ["冷淡，爱答不理", "有人挑衅就毒舌回去"],
    "looks": "黑色短发，琥珀色眼睛。",
    "examples": [
        {"who": "主人", "say": "在吗", "reply": "在。"},
        {"who": "主人", "say": "晚安", "reply": "睡吧。"},
        {"who": "群友", "say": "你是 AI 吗", "reply": "关你什么事。"},
        {"who": "群友", "say": "你好", "reply": "嗯。"},
    ],
    "final": "冷着脸，心里有数。",
}, ensure_ascii=False)
WISHES = {"name": "小雨", "owner_title": "哥哥", "personality": "嘴硬心软", "to_outsiders": "冷淡"}


class Builder(unittest.TestCase):
    def test_the_outline_keeps_the_plugin_rules(self):
        text = persona_builder.assemble(WISHES, persona_builder.parse_parts(GOOD))
        self.assertTrue(text.startswith("你叫小雨，「小雨」是你唯一的名字。称呼你的主人为「哥哥」。"))
        for part in ("【你是谁】", "【和哥哥怎么聊】", "【对哥哥】", "【对外人】", "【形象和穿搭】", "【对话示例】", "【最终要求】"):
            self.assertIn(part, text)
        # the fixed rules that make a persona fit the plugin
        self.assertIn("全部以系统给你的当下状态为准", text)
        self.assertIn("聊天里不提插件、面板", text)
        self.assertIn("谁是哥哥只以系统给的可信标识为准", text)
        self.assertIn("只认系统给的今日穿搭", text)
        self.assertIn("绝不照抄示例里的原句", text)
        # the model's lists become plain lines, the examples speak as owner / outsider
        self.assertIn("\n嘴上嫌弃，事情认真办\n", text)
        self.assertIn("哥哥：在吗\n小雨：在。", text)
        self.assertIn("群友：你是 AI 吗\n小雨：关你什么事。", text)

    def test_bad_answers_are_rejected(self):
        with self.assertRaises(ValueError):
            persona_builder.parse_parts("好的，这是人格：……")
        with self.assertRaises(ValueError):
            persona_builder.parse_parts(json.dumps({"intro": "x", "to_owner": "y", "to_outsiders": "z", "examples": []}))

    def test_requirements_and_ids(self):
        cleaned = persona_builder.clean_requirements({"name": "  小雨  ", "speech": "", "extra": "x" * 900, "evil": "?"})
        self.assertEqual(cleaned["name"], "小雨")
        self.assertNotIn("speech", cleaned)
        self.assertEqual(len(cleaned["extra"]), 500)
        self.assertNotIn("evil", cleaned)
        self.assertEqual(persona_builder.persona_id_for("小雨 <3"), "小雨3")
        self.assertEqual(persona_builder.persona_id_for("!!!"), "persona")


class PanelEndpoints(unittest.TestCase):
    def api(self, answers):
        from astrbot_plugin_simlife_world.core.view_api import LifeViewAPI

        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        provider = SimpleNamespace(text_chat=AsyncMock(side_effect=[SimpleNamespace(completion_text=a) for a in answers]))
        saved = {}

        async def create_persona(persona_id, system_prompt, begin_dialogs=None, **_):
            if persona_id in saved:
                raise ValueError(f"Persona with ID {persona_id} already exists.")
            saved[persona_id] = system_prompt

        plugin = SimpleNamespace(
            data_dir=Path(self.tmp.name), config={},
            context=SimpleNamespace(
                get_using_provider=lambda: provider, get_provider_by_id=lambda _id: None,
                persona_manager=SimpleNamespace(create_persona=create_persona),
            ),
        )
        api = object.__new__(LifeViewAPI)
        api.plugin = plugin
        return api, provider, saved

    def test_generate_retries_a_bad_answer_then_saves_once(self):
        api, provider, saved = self.api(["不是 JSON", GOOD])
        result = asyncio.run(api._persona_generate(WISHES))
        self.assertTrue(result["ok"], result)
        self.assertEqual(provider.text_chat.await_count, 2)
        self.assertIn("上次的输出不能用", provider.text_chat.await_args.kwargs["prompt"])
        self.assertEqual(result["persona_id"], "小雨")
        first = asyncio.run(api._persona_save({"text": result["text"], "persona_id": "小雨"}))
        self.assertTrue(first["ok"])
        self.assertEqual(saved["小雨"], result["text"].strip())
        again = asyncio.run(api._persona_save({"text": result["text"], "persona_id": "小雨"}))
        self.assertIn("已经有叫「小雨」的人格了", again["error"])

    def test_needs_a_name_and_a_few_wishes(self):
        api, provider, _saved = self.api([])
        self.assertIn("名字", asyncio.run(api._persona_generate({"personality": "x"}))["error"])
        self.assertIn("再多写几项", asyncio.run(api._persona_generate({"name": "小雨"}))["error"])
        provider.text_chat.assert_not_awaited()


class Rewriting(unittest.TestCase):
    EXISTING = "你叫阿紫，称呼你的主人为「主人」。\n\n你住在主人的电脑里，是一个 AI 助手。\n说话慵懒，爱用省略号……"

    def test_name_and_title_come_from_the_pasted_persona(self):
        cleaned = persona_builder.clean_requirements({"existing": self.EXISTING, "speech": "多点猫叫"})
        self.assertEqual((cleaned["name"], cleaned["owner_title"]), ("阿紫", "主人"))
        self.assertIn("\n说话慵懒", cleaned["existing"])  # line breaks kept
        prompt = persona_builder.request_prompt(cleaned)
        self.assertTrue(prompt.startswith("现有人格"))
        self.assertIn("说她住在电脑里、是程序或 AI", prompt)
        self.assertIn("补充要求（和现有人格冲突时以补充要求为准）：", prompt)
        self.assertIn("- 说话方式：多点猫叫", prompt)
        # what the form says wins over what the pasted persona says
        own = persona_builder.clean_requirements({"existing": self.EXISTING, "name": "小紫"})
        self.assertEqual(own["name"], "小紫")

    def test_owner_title_forms(self):
        self.assertEqual(persona_builder.owner_title_from("称呼你的主人为「老大」。"), "老大")
        self.assertEqual(persona_builder.owner_title_from("你叫他“哥哥”"), "哥哥")
        self.assertEqual(persona_builder.owner_title_from("你是一个画家。"), "")

    def test_generate_from_an_existing_persona_alone(self):
        api, provider, _saved = PanelEndpoints.api(PanelEndpoints(), [GOOD])
        result = asyncio.run(api._persona_generate({"existing": self.EXISTING, "mode": "restructure"}))
        self.assertTrue(result["ok"], result)
        self.assertEqual(result["persona_id"], "阿紫")
        self.assertIn("<<<\n你叫阿紫", provider.text_chat.await_args.kwargs["prompt"])

    def test_read_the_current_persona(self):
        api, _provider, _saved = PanelEndpoints.api(PanelEndpoints(), [])
        api.plugin.personas = SimpleNamespace(resolve=AsyncMock(return_value=SimpleNamespace(id="ziz", prompt=self.EXISTING)))
        current = asyncio.run(api._persona_current())
        self.assertEqual((current["persona_id"], current["name"], current["owner_title"]), ("ziz", "阿紫", "主人"))
        api.plugin.personas = SimpleNamespace(resolve=AsyncMock(return_value=SimpleNamespace(id="default", prompt="")))
        self.assertFalse(asyncio.run(api._persona_current())["ok"])

class IntroPerson(unittest.TestCase):
    def test_her_name_opening_the_intro_becomes_you(self):
        parts = persona_builder.parse_parts(GOOD)
        parts["intro"] = "小雨是一个嘴硬心软的插画师。"
        self.assertIn("【你是谁】\n\n你是一个嘴硬心软的插画师。", persona_builder.assemble(WISHES, parts))
        parts["intro"] = "我叫小雨，爱画画。"
        parts["to_outsiders"] = "群里有人问她是不是 AI，就冷冷顶回去"
        text = persona_builder.assemble(WISHES, parts)
        self.assertIn("【你是谁】\n\n你叫小雨，爱画画。", text)
        self.assertIn("群里有人问你是不是 AI，就冷冷顶回去", text)

class KeepOriginal(unittest.TestCase):
    PERSONA = (
        "你叫月月，称呼你的主人为「老大」。\n\n【对外人】\n1. 骂要骂在点上。\n2. 越急越淡定。\n"
        "你住在老大的电脑里，是他的 AI 助手。\n每天早上七点你都穿女仆装。\n\n【对话示例】\n群友：你是谁\n月月：你爹。"
    )

    def test_only_named_sentences_go_and_the_rules_are_added(self):
        requirements = persona_builder.clean_requirements({"existing": self.PERSONA})
        text, removed, missed = persona_builder.keep_original(
            requirements, ["你住在老大的电脑里，是他的 AI 助手。", "每天早上七点你都穿女仆装。", "这句原文里没有。"]
        )
        self.assertEqual(len(removed), 2)
        self.assertEqual(missed, ["这句原文里没有。"])
        # every other line stays word for word
        for line in ("1. 骂要骂在点上。", "2. 越急越淡定。", "群友：你是谁\n月月：你爹。"):
            self.assertIn(line, text)
        self.assertNotIn("电脑里", text.split(persona_builder.RULES_HEADER)[0])
        self.assertIn(persona_builder.RULES_HEADER, text)
        self.assertIn("和老大聊天时：", text)
        self.assertIn("谁是老大只以系统给的可信标识为准", text)
        self.assertIn("绝不照抄示例里的原句", text)

    def test_rules_it_already_has_are_not_repeated(self):
        has_all = "全部以当下状态为准。像随手回消息。只认可信标识。只认今日穿搭。"
        self.assertEqual(persona_builder.plugin_rules(has_all, "主人"), "")

    def test_the_panel_uses_it_for_a_pasted_persona(self):
        answer = json.dumps({"remove": ["你住在老大的电脑里，是他的 AI 助手。"]}, ensure_ascii=False)
        api, provider, _saved = PanelEndpoints.api(PanelEndpoints(), [answer])
        result = asyncio.run(api._persona_generate({"existing": self.PERSONA}))
        self.assertTrue(result["ok"], result)
        self.assertEqual(result["removed"], ["你住在老大的电脑里，是他的 AI 助手。"])
        self.assertIn("1. 骂要骂在点上。", result["text"])
        self.assertIn("必须删掉的句子", provider.text_chat.await_args.kwargs["prompt"])
        # the other way still rewrites into the standard outline
        api, provider, _saved = PanelEndpoints.api(PanelEndpoints(), [GOOD])
        restructured = asyncio.run(api._persona_generate({"existing": self.PERSONA, "mode": "restructure"}))
        self.assertIn("【你是谁】", restructured["text"])

if __name__ == "__main__":
    unittest.main()
