"""What the December chat logs showed about how she talks, and what now stops it.

Her own messages on 12-17 were diary entries sent every 20 minutes; her replies nodded first
(嗯/行/好) and then reported her own side. Every string below is from those logs.
"""

import unittest

from astrbot_plugin_simlife_world.core import reply_rhythm
from astrbot_plugin_simlife_world.core.human_style import HUMAN_PROACTIVE_RULE
from astrbot_plugin_simlife_world.core.message_generator import BRIEF_RETRY_NOTE, brief, rambling

DIARY = (
    "游完蹲在池边的时候胃里忽然有点烧得慌，应该是中午麻辣烫吃重了，这会儿就想喝口温水，等会儿回家煮点清淡的",
    "沙发上一眯眼差点睡沉，醒来翻手帐才发现本子快写满最后一页了。翻了翻，连今天游得扒池边那会儿都记了。",
    "坐公交回家路上，头发还没干透，风一吹凉飕飕的，还好带了围巾",
    "砂锅焖到味儿出来了，整间厨房都是香菇的味道，豆腐炖得有点老，不过我还是打算吃完",
    "琴谱上卡了好几天的那段，今天总算从头到尾顺下来了 又试着左右手合着弹了两遍，没有散",
)
NODS = [
    "那加几片肉吧，或者扔个蛋进去也行",
    "好 那明天一起去\n正好把那张合照也找出来，顺手把墙换了",
    "行 那你自己慢慢弄",
    "嗯 那我回去就把旧的换下来",
]


class OneThingPerMessage(unittest.TestCase):
    def test_a_diary_entry_is_not_a_message(self):
        for text in DIARY:
            with self.subTest(text[:12]):
                self.assertTrue(rambling(text))
        for fine in (
            "邻居家那只橘猫又来我窗台晒太阳了，胖得窗台都快放不下",
            "跑完步下楼梯腿在抖，明天大概要扶着墙走了",
            "游完泳胃有点烧，中午麻辣烫吃重了",
            "天一下子黑了，像要下大雨，你今天带伞了没",
            "晚上想吃火锅",
        ):
            with self.subTest(fine):
                self.assertFalse(rambling(fine))

    def test_only_the_first_thing_is_kept(self):
        self.assertEqual(brief(DIARY[0]), "游完蹲在池边的时候胃里忽然有点烧得慌，应该是中午麻辣烫吃重了")
        self.assertEqual(brief(DIARY[1]), "沙发上一眯眼差点睡沉，醒来翻手帐才发现本子快写满最后一页了")
        self.assertEqual(brief(DIARY[4]), "琴谱上卡了好几天的那段，今天总算从头到尾顺下来了")
        for text in DIARY:
            self.assertFalse(rambling(brief(text)), brief(text))
        self.assertEqual(brief("晚上想吃火锅"), "晚上想吃火锅")

    def test_a_word_to_him_at_the_end_stays(self):
        text = "书翻到一半眼睛就开始打架，月亮挂画被我扶正了，看着顺眼多了。老大也早点睡呀"
        self.assertEqual(brief(text), "书翻到一半眼睛就开始打架，月亮挂画被我扶正了。老大也早点睡呀")

    def test_the_rule_no_longer_asks_for_more_detail(self):
        self.assertNotIn("不要只报一件事就停", HUMAN_PROACTIVE_RULE)
        self.assertIn("一条只说一件事", HUMAN_PROACTIVE_RULE)
        self.assertIn("日记", BRIEF_RETRY_NOTE)


class NoddingFirst(unittest.TestCase):
    def test_another_nod_is_dropped(self):
        self.assertEqual(reply_rhythm.drop_ack_opener("嗯 到了小馆就回你", NODS), "到了小馆就回你")
        self.assertEqual(reply_rhythm.drop_ack_opener("行，那我晚点再弄。", NODS), "那我晚点再弄。")

    def test_a_nod_that_answers_stays(self):
        self.assertEqual(reply_rhythm.drop_ack_opener("嗯 吃过了", NODS, asked=True), "嗯 吃过了")
        self.assertEqual(reply_rhythm.drop_ack_opener("嗯 好", NODS), "嗯 好")  # nothing else would be left
        self.assertEqual(reply_rhythm.drop_ack_opener("嗯 到了小馆就回你", NODS[:2]), "嗯 到了小馆就回你")  # not a habit yet
        self.assertEqual(reply_rhythm.drop_ack_opener("好看 你画的吗", NODS), "好看 你画的吗")  # 好看 is not a nod

    def test_the_note_names_the_habit(self):
        note = reply_rhythm.rhythm_note(NODS, "扶正了", seed="x")
        self.assertIn("别先应声", note)
        self.assertEqual(reply_rhythm.rhythm_note(["没剪 本来就不长", "池边的吹风机坏了", "那加几片肉吧"], "扶正了", seed="x"), "")


class HerSideNobodyAskedFor(unittest.TestCase):
    def test_a_report_from_her_side_is_dropped(self):
        reply = "那明天一起去。我这拼盘慢慢吃也快见底了。"
        self.assertEqual(reply_rhythm.drop_status_tail(reply, "明天带你去买本新的"), "那明天一起去。")

    def test_answers_and_joining_in_stay(self):
        for reply, said in (
            ("知道了。我这就去拿。", "帮我拿下快递"),
            ("真的假的。我这边也下雨了。", "我这下雨了"),
            ("刚吃完。我这拼盘快见底了。", "你在干嘛"),
        ):
            with self.subTest(reply):
                self.assertEqual(reply_rhythm.drop_status_tail(reply, said), reply)


class LaughingAndAsking(unittest.TestCase):
    plain = ["没剪 本来就不长", "池边的吹风机坏了", "那加几片肉吧", "头发又短又薄"]

    def test_she_laughs_along(self):
        self.assertIn("跟着乐", reply_rhythm.rhythm_note(self.plain, "哈哈哈哈 笑死", seed="x"))

    def test_she_may_ask_about_his_day_once_in_a_while(self):
        self.assertIn("顺口问一句", reply_rhythm.rhythm_note(self.plain, "我今天去打了一下午羽毛球", seed="x"))
        asked = self.plain[:3] + ["打了多久啊"]
        self.assertNotIn("顺口问一句", reply_rhythm.rhythm_note(asked, "我今天去打了一下午羽毛球", seed="x"))


if __name__ == "__main__":
    unittest.main()
