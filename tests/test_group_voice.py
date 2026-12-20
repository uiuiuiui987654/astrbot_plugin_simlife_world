"""群里接话别像人机：复述群友的话再下评语、点评腔、编经历、太长。

句子都来自 12 月 3–4 日两个群的真实记录。
"""

import asyncio
import json
import unittest
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from zoneinfo import ZoneInfo

from astrbot_plugin_simlife_world.core import group_chatter
from astrbot_plugin_simlife_world.core.group_voice import drop_echo_lead, problems
from astrbot_plugin_simlife_world.core.message_generator import ProactiveMessageGenerator
from astrbot_plugin_simlife_world.core.persona import PersonaContext

GROUP = "aiocqhttp:GroupMessage:1"
NOW = datetime(2026, 12, 4, 21, 0, tzinfo=ZoneInfo("Asia/Shanghai"))


class EchoLead(unittest.TestCase):
    def test_their_words_read_back_are_cut(self):
        cases = [
            ("一晚上两个国士，运气全让一个人占了", "芙墨：一晚上两个国士", "运气全让一个人占了"),
            ("多付十几块外卖费买个玩偶，这账怎么算都亏啊", "Monika：多付了十多块的外卖费（", "这账怎么算都亏啊"),
            ("战雷啊，我手残玩不来", "Nix：话说回头战雷谁玩", "我手残玩不来"),
            ("15M还嫌慢，我这儿开个图都要转半天", "[6分钟前] Nix：qos到15M了", "我这儿开个图都要转半天"),
        ]
        for text, said, left in cases:
            self.assertEqual(drop_echo_lead(text, [said]), left, text)

    def test_her_own_opening_stays(self):
        cases = [
            ("馒头带馅不就是包子吗，这词换得也太绕了", "超级：馒头还能带馅"),  # a guess is her reaction
            ("等一下，智识星神登神是什么", "晴酱：4年后智识星神登神…"),
            ("一晚上两个国士，绝了", "芙墨：一晚上两个国士"),  # too little would be left
            ("同名同姓撞上热搜，这误会够离谱的", "凭栏：这个雷军不是小米的雷军"),
            ("3D打印机现在真这么便宜了？", "自娱自乐：3d 打印机这么便宜吗？"),
        ]
        for text, said in cases:
            self.assertEqual(drop_echo_lead(text, [said]), text, text)


class Problems(unittest.TestCase):
    def test_what_reads_like_a_bot(self):
        cases = [
            ("2-1把tm干下去，这不叫比赛，这叫剧本", "这不叫"),
            ("赢了怕也是拿困换的", "怕是"),
            ("时间长了就跟养了只不干活的帕鲁一样", "一样"),
            ("打死仇这东西，血条掉得快", "这东西"),
            ("外放记得小点声，我上次看类似的玩意儿差点被吓一跳", "经历"),
            ("爆率真的玄，有时候随手一抽就出，认真攒半天反而啥都没有", "太长"),
        ]
        for text, word in cases:
            self.assertTrue(any(word in found for found in problems(text)), (text, problems(text)))

    def test_lines_like_the_groups_pass(self):
        for text in ("笑死", "好截", "真的假的", "运气全让一个人占了", "3D打印机现在真这么便宜了？", "这账怎么算都亏啊", "老猪是谁啊"):
            self.assertEqual(problems(text), [], text)


def row(minutes, name, text):
    moment = (NOW - timedelta(minutes=minutes)).astimezone(timezone.utc).replace(tzinfo=None)
    return SimpleNamespace(id=1000 - minutes, created_at=moment, sender_id=name, sender_name=name,
                           content={"type": "user", "message": [{"type": "plain", "text": text}]})


class Chatter(unittest.TestCase):
    def test_older_lines_say_how_old_they_are(self):
        lines = group_chatter.lines_since_her([row(23, "力曼", "打牌"), row(1, "米米", "卧槽")], NOW)
        self.assertEqual(lines, ["[23分钟前] 力曼：打牌", "米米：卧槽"])

    def test_a_scheduled_group_message_reads_only_fresh_talk(self):
        rows = [row(37, "帕鲁", "反正我bot也不常开，没想好开着干嘛")]
        self.assertTrue(group_chatter.lines_since_her(rows, NOW))
        self.assertEqual(group_chatter.lines_since_her(rows, NOW, window=group_chatter.FRESH_WINDOW), [])


class Scripted:
    def __init__(self, answers):
        self.answers, self.prompts = list(answers), []

    async def text_chat(self, prompt, session_id):
        self.prompts.append(prompt)
        return SimpleNamespace(completion_text=self.answers.pop(0))


def send(text):
    return json.dumps({"decision": "send", "reason": "想接", "text": text, "unknown": []}, ensure_ascii=False)


class Writing(unittest.TestCase):
    def chime(self, *answers):
        provider = Scripted(answers)
        context = SimpleNamespace(get_provider_by_id=lambda _: None, get_using_provider=lambda: provider)
        generator = ProactiveMessageGenerator(context, {"delivery_settings": {"recent_chat_messages": 0}})
        chatter = ["芙墨：一晚上两个国士"]
        text = asyncio.run(generator.generate(
            umo=GROUP, persona=PersonaContext("alice", "persona"), current_time=NOW, current_state="在群里",
            intent="看到群里在聊\n- " + chatter[0], unanswered_count=0, decide=True, include_history=False,
            group_mode=True, chiming=True, chatter=chatter,
        ))
        return text, provider.prompts

    def test_the_read_back_is_cut_without_asking_again(self):
        text, prompts = self.chime(send("一晚上两个国士，运气全让一个人占了"))
        self.assertEqual(text, "运气全让一个人占了")
        self.assertEqual(len(prompts), 1)

    def test_a_verdict_is_written_once_more(self):
        text, prompts = self.chime(send("国士这东西也就看脸的事"), send("运气这么好的吗"))
        self.assertEqual(text, "运气这么好的吗")
        self.assertIn("【重写要求】", prompts[1])
        self.assertIn("国士这东西也就看脸的事", prompts[1])

    def test_still_a_bot_after_the_rewrite_says_nothing(self):
        text, prompts = self.chime(send("这不叫打牌，这叫开挂"), send("这不叫运气，这叫命"))
        self.assertEqual(text, "")
        self.assertEqual(len(prompts), 2)


if __name__ == "__main__":
    unittest.main()
