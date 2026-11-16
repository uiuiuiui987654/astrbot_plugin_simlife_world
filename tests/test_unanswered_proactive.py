"""Self-initiated messages while he hasn't answered: no chasing the same thing."""

import asyncio
import json
import unittest
from datetime import datetime
from types import SimpleNamespace
from zoneinfo import ZoneInfo

from astrbot_plugin_simlife_world.core.message_generator import (
    PROACTIVE_MARK,
    ProactiveMessageGenerator,
    chases_unanswered,
)
from astrbot_plugin_simlife_world.core.persona import PersonaContext

NOW = datetime(2026, 11, 11, 15, 0, tzinfo=ZoneInfo("Asia/Shanghai"))

# her three messages from a real afternoon, sent while he was busy (newest first)
REAL = [
    "拉伸拉到一半想起刚买的腊肠和玉米还搁门口，等会儿得收进冰箱。你视频刷到有意思的没，还是又给算法喂了一下午。",
    "刚才窝沙发上眯了一会儿，醒来嘴里还发苦。你刷那视频刷出什么了，分我点乐子。",
]


class Chasing(unittest.TestCase):
    def test_prose_is_caught(self):
        from astrbot_plugin_simlife_world.core.message_generator import too_literary

        # what a local 20B model wrote
        self.assertTrue(too_literary("窗外的鸟儿在枝头鸣叫，像小鼓点给我节奏，我把画笔轻轻蘸进淡蓝色，像把天空藏进笔尖。"))
        self.assertTrue(too_literary("早餐吃了鸡蛋灌饼，刚把画架前的画笔擦干，窗外多云的光斑在木纹墙上跳舞，仿佛在打招呼。"))
        # … and after the similes were banned: scenery with no "像" in it
        self.assertTrue(too_literary("窗光从西北角斜射进来，给我这幅海藻画添了层薄雾，感觉特别有层次。"))
        self.assertTrue(too_literary("我把咖啡豆研磨成粉，香气跟剩菜味道一起在厨房里打旋；窗外的光斑在桌面上跳舞。"))
        self.assertTrue(too_literary("浴缸里的水声跟窗外的鸟鸣合成了小曲，我正把面膜敷到脸上。"))
        self.assertFalse(too_literary("厨房一股香气，隔壁又在炖肉了"))
        # from the next run: one simile next to one painted word, and smells drifting through the house
        self.assertTrue(too_literary("拉面汤里撒了点辣椒粉，热气腾腾，我的淡蓝针织开衫被轻轻拂起，感觉像在画面里跳舞"))
        self.assertTrue(too_literary("刚做完鸡蛋灌饼，面粉和鸡蛋的香味在书房里飘开，配上脆脆的生菜，早餐瞬间变得暖心。"))
        # and the run after that
        self.assertTrue(too_literary("洗碗的时候我穿着淡粉色，阳光透过窗子洒在木台面上，突然想起你说的面试，结果出来了吗？"))
        self.assertTrue(too_literary("早餐我做了蔬菜蛋饼，金黄的表面在窗光里闪闪发亮。"))
        self.assertFalse(too_literary("天一下子黑了，像要下大雨，你今天带伞了没"))
        self.assertFalse(too_literary("邻居家炖肉的香味飘进来了，馋死我"))
        from astrbot_plugin_simlife_world.core.message_generator import plainer

        self.assertEqual(
            plainer("我把咖啡豆研磨成粉，香气跟剩菜味道一起在厨房里打旋；窗外的光斑在桌面上跳舞。"),
            "我把咖啡豆研磨成粉",
        )
        # what she wrote with DeepSeek on 11-11
        self.assertFalse(too_literary("刚在下坡那阵风吹得我差点哼歌，现在腿一软就瘫沙发上不想动了。"))
        self.assertFalse(too_literary("邻居家那只橘猫又来我窗台晒太阳了，胖得窗台都快放不下"))

    def test_she_does_not_describe_her_own_outfit(self):
        from astrbot_plugin_simlife_world.core.message_generator import drop_outfit_talk, too_literary

        # real proactive messages from a local model
        self.assertEqual(
            drop_outfit_talk("今天把人物的表情定好，草图顺利落地。穿着粉色蝴蝶结发箍的我，像跑到终点那样爽。"),
            "今天把人物的表情定好，草图顺利落地。像跑到终点那样爽。",
        )
        self.assertEqual(
            drop_outfit_talk("刚把这幅插画的最后一笔勾完，我穿着粉色蕾丝衬衫，整幅画都暖暖的。"),
            "刚把这幅插画的最后一笔勾完，整幅画都暖暖的。",
        )
        # about clothes on purpose, or nothing else to say: left alone
        self.assertIn("新买的", drop_outfit_talk("新买的毛衣到了，穿着刚好", "想给主人看看新买的衣服"))
        self.assertEqual(drop_outfit_talk("穿着拖鞋。"), "穿着拖鞋。")
        self.assertEqual(drop_outfit_talk("今天好冷，暖气开大了"), "今天好冷，暖气开大了")
        # and the scenery that got through last time
        self.assertTrue(too_literary("我抬头看到落地灯投下柔和的光，书页像水晶一样闪闪发光。"))
        self.assertTrue(too_literary("午餐刚吃完，桌面上留下一点细碎的海苔碎，像小星星一样点缀着。"))
        self.assertTrue(too_literary("公交站的墙上贴着一张新开的插画展海报，颜色像午后的阳光一样温暖。"))
        self.assertFalse(too_literary("今天阳光不错，想出去走走"))

    def test_a_timetable_is_not_a_message(self):
        from astrbot_plugin_simlife_world.core.message_generator import reads_like_itinerary

        # a real proactive message from a local model
        self.assertTrue(reads_like_itinerary("今天在画室继续画稿，下午想去跑步，然后翻翻新买的书。"))
        self.assertTrue(reads_like_itinerary("上午先去菜市场，中午回来做饭，晚上看部电影"))
        for fine in (
            "天一下子黑了，像要下大雨，你今天带伞了没",
            "晚上想吃火锅，馋了一下午",
            "跑完步下楼梯腿在抖，明天大概要扶着墙走了",
            "下午然后",  # markers but no clauses
        ):
            self.assertFalse(reads_like_itinerary(fine), fine)

    def test_still_prose_after_the_rewrite_loses_its_similes(self):
        from astrbot_plugin_simlife_world.core.message_generator import wrong_season

        self.assertEqual(wrong_season("路边食堂的灯笼晃动，像小星星点缀在夏日街头。", 11), "夏日")
        self.assertEqual(wrong_season("热得像三伏天", 7), "")
        self.assertEqual(wrong_season("窗外飘雪了", 7), "飘雪")
        self.assertEqual(wrong_season("夏天的衣服收起来了", 10), "")  # autumn: putting summer clothes away is fine
        from astrbot_plugin_simlife_world.core.message_generator import plainer

        text = "刚把烤鸡腿切开，外酥里嫩的香气瞬间把客厅变成小型香薰屋，连水族箱里的小鱼都像跟着节奏摇摆。"
        self.assertEqual(plainer(text), "刚把烤鸡腿切开，外酥里嫩的香气瞬间把客厅变成小型香薰屋")
        self.assertEqual(plainer("像像像"), "像像像")

    def test_the_real_afternoon_counts_as_chasing(self):
        self.assertTrue(chases_unanswered(REAL[0], REAL[1:], 1))
        third = "你那一整个下午刷视频的劲儿，这会儿该歇了吧。我在阳台晒太阳，风一吹铃铛响。"
        self.assertTrue(chases_unanswered(third, REAL, 2))

    def test_a_new_little_thing_is_fine(self):
        self.assertFalse(chases_unanswered("阳台的铃铛被风吹得响个不停，吵得我都困了", REAL, 2))
        self.assertFalse(chases_unanswered("楼下那只橘猫又来蹭饭了", REAL[1:], 1))

    def test_asking_him_again_after_two_unanswered(self):
        self.assertTrue(chases_unanswered("晚饭你打算吃啥呢", REAL, 2))
        self.assertFalse(chases_unanswered("晚饭你打算吃啥呢", REAL[1:], 1))

    def test_nothing_unanswered(self):
        self.assertFalse(chases_unanswered(REAL[0], [], 0))


class Provider:
    def __init__(self, answers):
        self.answers, self.prompts = list(answers), []

    async def text_chat(self, prompt, session_id):
        self.prompts.append(prompt)
        return SimpleNamespace(completion_text=self.answers.pop(0))


class Conversations:
    def __init__(self, history):
        self.history = history

    async def get_curr_conversation_id(self, umo):
        return "c1"

    async def get_conversation(self, umo, cid):
        return SimpleNamespace(history=json.dumps(self.history, ensure_ascii=False))


def history(*her):
    items = [{"role": "user", "content": "刷视频呢"}, {"role": "assistant", "content": "刷什么呢"}]
    for line in her:
        items += [{"role": "user", "content": PROACTIVE_MARK + "\n起因：想说点什么"}, {"role": "assistant", "content": line}]
    return items


def write(provider, past, unanswered, asking=False):
    context = SimpleNamespace(
        conversation_manager=Conversations(past),
        get_using_provider=lambda: provider,
        get_provider_by_id=lambda _id: None,
    )
    generator = ProactiveMessageGenerator(context, {"delivery_settings": {"proactive_prompt": "{intent}"}})
    return asyncio.run(
        generator.generate(
            umo="qq:FriendMessage:1",
            persona=PersonaContext("p", "persona"),
            current_time=NOW,
            current_state="晒太阳",
            intent="想说点什么",
            unanswered_count=unanswered,
            asking=asking,
        )
    )


class Generating(unittest.TestCase):
    def test_unanswered_messages_are_quoted_instead_of_the_follow_up_rule(self):
        provider = Provider(["楼下那只橘猫又来蹭饭了"])
        self.assertEqual(write(provider, history(REAL[1]), 1), "楼下那只橘猫又来蹭饭了")
        prompt = provider.prompts[0]
        self.assertIn("【他还没回你】", prompt)
        self.assertIn(REAL[1], prompt)
        self.assertNotIn("【衔接要求】", prompt)

    def test_a_chasing_message_is_rewritten_then_dropped(self):
        provider = Provider([REAL[0], "楼下那只橘猫又来蹭饭了"])
        self.assertEqual(write(provider, history(REAL[1]), 1), "楼下那只橘猫又来蹭饭了")
        self.assertIn("【重写要求】", provider.prompts[1])
        stubborn = Provider([REAL[0], REAL[0]])
        self.assertEqual(write(stubborn, history(REAL[1]), 1), "")

    def test_his_reply_resets_the_tail(self):
        past = history(REAL[1]) + [{"role": "user", "content": "刚忙完"}, {"role": "assistant", "content": "行"}]
        provider = Provider(["你视频刷到有意思的没"])
        self.assertEqual(write(provider, past, 0), "你视频刷到有意思的没")
        self.assertNotIn("【他还没回你】", provider.prompts[0])

    def test_a_due_follow_up_may_still_ask(self):
        provider = Provider(["面试怎么样了"])
        self.assertEqual(write(provider, history(*REAL[::-1]), 2, asking=True), "面试怎么样了")


if __name__ == "__main__":
    unittest.main()
