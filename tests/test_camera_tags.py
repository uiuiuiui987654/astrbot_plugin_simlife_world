"""The tags the camera sends to the drawing model: her real clothes, what she is doing, nothing negated."""

import unittest

from astrbot_plugin_simlife_world.core import camera_outfit, camera_prompt

# a real day's outfit from a live plan (2026-11-11), details included
RETRO = [
    {"category": "hairstyle", "name": "银白长发光松侧辫", "details": "从耳后编起，辫尾留几缕碎发，耳鳍自然露出"},
    {"category": "headwear", "name": "深棕细格发带", "details": "系在辫子起点，压住碎发，衬复古色调"},
    {"category": "underwear", "name": "雾紫无痕内衣", "details": "贴身不显痕，配高领针织衫不勒"},
    {"category": "underpants", "name": "雾紫棉质内裤", "details": "低腰款，久坐看展也舒服"},
    {"category": "top", "name": "雾霾蓝高领针织衫", "details": "薄款细针织，塞进裙腰显比例"},
    {"category": "bottom", "name": "深棕格纹半身裙", "details": "中长A字，羊毛混纺，走路带一点摆"},
    {"category": "outerwear", "name": "焦糖色粗针开衫", "details": "敞开穿，早晚挡凉，中午脱了搭包上；另备一件米色薄外套"},
    {"category": "legwear", "name": "深棕薄连裤袜", "details": "秋季款，配半裙不冷腿"},
    {"category": "shoes", "name": "棕色马衔扣乐福鞋", "details": "低跟好走路，逛展和骑车都撑得住"},
    {"category": "accessory", "name": "银色鲸鱼耳坠", "details": "固定款，配雾紫眼睛的淡色调刚好"},
    {"category": "accessory", "name": "细框圆眼镜", "details": "没度数，纯装饰，看展时戴上更文艺"},
    {"category": "bag", "name": "米白帆布托特包", "details": "装手账本、钢笔和展览票根，肩带调短"},
    {"category": "makeup", "name": "雾面豆沙唇搭浅棕眼影", "details": "淡妆，眉毛顺一下，不抢针织衫的色"},
    {"category": "fragrance", "name": "木质雪松淡香", "details": "点在手腕，凑近才闻得到"},
]
# 2026-11-03: the details talk about pajamas and a dress she is not wearing
COZY = [
    {"category": "hairstyle", "name": "随手扎的低马尾", "details": "松松散散扎在脑后"},
    {"category": "underwear", "name": "白色无痕软杯内衣", "details": "配浅色裙装不显痕"},
    {"category": "top", "name": "白紫鲸鱼女仆裙", "details": "固定衣柜主套装"},
    {"category": "outerwear", "name": "浅灰紫色连帽卫衣外套", "details": "宽松垂坠"},
    {"category": "bottom", "name": "藕荷色棉感束脚长裤", "details": "松紧腰抽绳"},
    {"category": "legwear", "name": "白色短袜", "details": "棉质吸汗"},
    {"category": "shoes", "name": "白紫配色的软底运动鞋", "details": "轻便软弹"},
    {"category": "other", "name": "毛绒鲸鱼发夹", "details": "夹在鬓边，跟睡衣鲸鱼主题呼应，居家感拉满"},
]
SPORTY = [
    {"category": "hairstyle", "name": "高马尾", "details": ""},
    {"category": "top", "name": "浅灰运动卫衣", "details": ""},
    {"category": "bottom", "name": "深紫束脚运动裤", "details": ""},
    {"category": "outerwear", "name": "白色宽松短外套", "details": ""},
    {"category": "shoes", "name": "白色运动鞋", "details": ""},
    {"category": "accessory", "name": "细银项链", "details": ""},
]


def state(activity, location="二楼·画室", *, items=RETRO, at="10:30:00", weather="多云", scene="", sleepwear=False):
    home = any(room in location for room in ("卧室", "厨房", "客厅", "书房", "餐厅", "浴室", "阳台", "健身", "画室", "衣帽间"))
    return {
        "now": {
            "activity": activity, "location": location, "room": location.split("·")[-1] if home else "",
            "kind": "home" if home else "outside", "scene": scene, "state": "",
        },
        "now_time": at,
        "weather": {"description": weather},
        "appearance": {"description": "今天的穿搭", "is_sleepwear": sleepwear},
        "outfit": {"items": items},
    }


def prompt(*args, **kwargs):
    return camera_prompt.build_prompt(state(*args, **kwargs), target="character", style_prompt="STYLE")[0]


class Outfit(unittest.TestCase):
    def test_each_garment_with_its_colour(self):
        tags = camera_outfit.outfit_tags(state("看展", "美术馆", scene="museum"), at_home=False)
        self.assertEqual(
            tags,
            ["side braid", "dusty blue turtleneck sweater", "dark brown plaid midi skirt", "caramel brown cardigan",
             "dark brown pantyhose", "brown loafers", "dark brown plaid hairband", "silver earrings", "round glasses",
             "off-white tote bag"],
        )

    def test_at_home_the_coat_shoes_and_bag_are_off(self):
        tags = camera_outfit.outfit_tags(state("画线稿"), at_home=True)
        self.assertIn("dusty blue turtleneck sweater", tags)
        self.assertIn("indoor slippers", tags)
        for gone in ("caramel brown cardigan", "brown loafers", "off-white tote bag"):
            self.assertNotIn(gone, tags)
        self.assertIn("round glasses", tags)

    def test_underwear_makeup_and_the_details_are_never_drawn(self):
        text = ", ".join(camera_outfit.outfit_tags(state("散步", "公园", items=COZY, scene="park"), at_home=False))
        # before: "跟睡衣鲸鱼主题呼应" added pajamas, "配浅色裙装" a dress
        for wrong in ("pajama", "casual dress", "underwear", "bra", "lip"):
            self.assertNotIn(wrong, text)
        self.assertIn("white and lavender frilly maid dress", text)
        self.assertIn("pale lilac jogger pants", text)
        self.assertIn("low ponytail", text)

    def test_colours(self):
        self.assertEqual(camera_outfit.color_of("雾霾蓝高领针织衫"), "dusty blue")
        self.assertEqual(camera_outfit.color_of("白紫拼色薄外套"), "white and lavender")
        self.assertEqual(camera_outfit.color_of("棕色马衔扣乐福鞋"), "brown")
        self.assertEqual(camera_outfit.color_of("高马尾"), "")

    def test_a_plan_without_items_still_gets_clothes(self):
        bare = state("看书", "一楼·客厅", items=[])
        bare["appearance"]["description"] = "白色针织短袖配浅紫直筒休闲裤，白色运动鞋"
        text = camera_prompt.build_prompt(bare, target="character", style_prompt="STYLE")[0]
        self.assertIn("white short-sleeve knit top", text)
        self.assertNotIn("sneakers", text)  # at home


class Doing(unittest.TestCase):
    def test_cooking_is_recognised_from_the_recipe_line(self):
        text = prompt("下楼做小米粥配咸鸭蛋（食材：小米、咸鸭蛋；做法：小米小火熬成粥）", "一楼·厨房")
        self.assertIn("standing at the kitchen counter cooking", text)
        self.assertNotIn("eating", text)  # before: "sitting at the table eating and drinking"

    def test_the_coffee_table_is_not_a_meal(self):
        text = prompt("在客厅茶几旁翻杂志", "一楼·客厅")
        self.assertNotIn("eating", text)
        self.assertIn("eating", prompt("吃番茄牛腩面，饭后整理餐具", "一楼·餐厅"))

    def test_what_she_really_does_at_home(self):
        self.assertIn("drawing on a pen display", prompt("在画室用数位屏勾一会儿线稿，试两支新笔刷"))
        self.assertIn("full-length mirror", prompt("在衣帽间全身镜前整理今天这套运动活力风搭配", "二楼·衣帽间", items=SPORTY))
        self.assertIn("record player", prompt("在客厅黑胶唱片机旁选一张唱片听", "一楼·客厅"))
        self.assertIn("washing dishes", prompt("收拾厨房，洗好碗碟放进洗碗机", "一楼·厨房"))

    def test_no_made_up_activity(self):
        # before: "relaxing at home" for anything unknown, outdoors too
        self.assertNotIn("relaxing at home", prompt("坐一会儿", "公园", scene="park"))
        self.assertEqual(camera_prompt._english_activity("坐一会儿"), "")
        self.assertEqual(camera_prompt._english_activity("做一组核心训练，累了就躺平听黑胶"), "doing core exercises")

    def test_a_sporty_style_is_not_a_workout(self):
        closet = state("在衣帽间全身镜前整理今天这套运动活力风搭配", "二楼·衣帽间", items=SPORTY)
        self.assertFalse(camera_prompt._is_workout(closet))
        self.assertFalse(camera_prompt._is_workout(state("在书房用手账本记录今天的运动量", "二楼·书房")))
        self.assertTrue(camera_prompt._is_workout(state("在健身室跑步机上慢跑热身", "一楼·健身室")))
        # before: "athletic top, dark grey leggings" in the closet
        text = camera_prompt.build_prompt(closet, target="character", style_prompt="STYLE")[0]
        self.assertIn("light grey sweatshirt", text)
        self.assertNotIn("leggings", text)

    def test_her_own_sports_clothes_on_a_sporty_day(self):
        text = prompt("在健身室跑步机上慢跑热身", "一楼·健身室", items=SPORTY)
        self.assertIn("dark purple jogger pants", text)
        self.assertIn("jogging on a treadmill", text)
        other = prompt("在健身室跑步机上慢跑热身", "一楼·健身室")
        self.assertIn("athletic top", other)  # a skirt day: she changes


class Prompt(unittest.TestCase):
    def test_nothing_is_negated_in_the_positive_prompt(self):
        for text in (
            prompt("在画室用数位屏勾线稿"),
            prompt("睡觉，鲸鱼印花睡衣裹着被子", "二楼·卧室", at="23:40:00"),
            prompt("用浴盐泡澡听播客", "一楼·浴室", at="21:10:00"),
            prompt("撑伞步行去书店", "路上", scene="transit", weather="小雨", at="15:20:00"),
            camera_prompt.build_prompt(state("看书", "一楼·客厅", items=SPORTY), target="character", style_prompt="STYLE")[0],
        ):
            self.assertNotRegex(text, r"(^|, |\()no ", text)

    def test_the_negations_are_in_the_negative_prompt(self):
        style = "masterpiece, anime illustration, no text, no watermark"
        positive, avoid = camera_prompt.split_negations(style)
        self.assertEqual(positive, "masterpiece, anime illustration")
        self.assertEqual(avoid, ["text", "watermark"])
        pants = state("看书", "一楼·客厅", items=SPORTY)
        text = camera_prompt.build_prompt(pants, target="character", style_prompt=style)[0]
        negative = camera_prompt.negative_for(pants, target="character", prompt=text, base="lowres, watermark", style=style)
        self.assertNotIn("no text", text)
        for tag in ("lowres", "text", "watermark", "skirt", "dress", "extra limbs", "outdoor shoes"):
            self.assertIn(tag, negative.split(", "), tag)
        self.assertEqual(negative.count("watermark"), 1)
        self.assertIn("moon", negative)  # 10:30: keep the night out

    def test_a_room_photo_has_nobody_in_it(self):
        room = state("看书", "一楼·客厅", at="21:00:00")
        text = camera_prompt.build_prompt(room, target="room", style_prompt="anime background, no text")[0]
        self.assertIn("no humans", text)
        self.assertNotIn("no text", text)
        negative = camera_prompt.negative_for(room, target="room", prompt=text, base="lowres", style="anime background, no text")
        for tag in ("1girl", "people", "text"):
            self.assertIn(tag, negative.split(", "))

    def test_a_street_at_night_is_lit_by_street_lights(self):
        text = prompt("步行回家", "路上", scene="transit", at="21:30:00", weather="晴朗")
        self.assertIn("street lights", text)
        self.assertNotIn("indoor lighting", text)  # before: a street with "warm indoor lighting, window with night sky"
        self.assertIn("warm indoor lighting", prompt("看书", "一楼·客厅", at="21:30:00"))

    def test_indoors_the_weather_is_only_rain_at_the_window(self):
        self.assertNotIn("partly cloudy", prompt("看书", "一楼·客厅"))
        self.assertIn("rain outside the window", prompt("看书", "一楼·客厅", weather="小雨"))
        self.assertIn("partly cloudy", prompt("散步", "公园", scene="park"))

    def test_no_tag_twice_and_the_furniture_that_is_there(self):
        items = [{"room": "客厅", "name": "水族箱"}, {"room": "客厅", "name": "黑胶唱片机"}, {"room": "客厅", "name": "布艺沙发"},
                 {"room": "卧室", "name": "床头灯"}]
        text = camera_prompt.build_prompt(state("看书", "一楼·客厅"), target="character", style_prompt="STYLE", home_items=items)[0]
        tags = camera_prompt._split_tags(text)
        self.assertEqual(len(tags), len({tag.lower() for tag in tags}))
        self.assertIn("aquarium", tags)
        self.assertIn("record player", tags)
        self.assertNotIn("bedside lamp", tags)
        self.assertEqual(tags.count("sofa"), 1)

    def test_her_eyes_are_on_what_she_is_doing(self):
        cooking = state("做小米粥（食材：小米；做法：小火熬）", "一楼·厨房")
        text = camera_prompt.build_prompt(cooking, target="character", style_prompt="STYLE")[0]
        self.assertIn("looking down at the pan", text)
        self.assertIn("looking at viewer", camera_prompt.negative_for(cooking, target="character", prompt=text, base="lowres"))
        self.assertIn("looking at the mirror", prompt("在衣帽间全身镜前整理搭配", "二楼·衣帽间"))
        self.assertIn("looking down at her work", prompt("在画室用数位屏勾线稿"))
        self.assertIn("looking down at the book", prompt("看书", "一楼·客厅"))
        self.assertIn("closed eyes", prompt("睡觉", "二楼·卧室", at="23:40:00"))
        self.assertIn("looking ahead", prompt("步行回家", "路上", scene="transit"))
        # a selfie asked for through the chat tool still looks at the camera
        selfie = camera_prompt.build_anime_prompt(state("看书", "一楼·客厅"), style_prompt="STYLE", extra_prompt="selfie, looking at viewer")
        self.assertNotIn("candid shot", selfie)
        self.assertNotIn("looking at viewer", camera_prompt.negative_for(state("看书", "一楼·客厅"), target="character", prompt=selfie, base="lowres").replace("selfie, looking at viewer", ""))

    def test_drawing_digitally_is_not_at_an_easel(self):
        # a real photo put her at an easel while the schedule said pen display
        items = [{"room": "画室", "name": "画架"}, {"room": "画室", "name": "数位屏"}]
        text = camera_prompt.build_prompt(
            state("在画室用数位屏勾一会儿线稿"), target="character", style_prompt="STYLE", home_items=items
        )[0]
        tags = camera_prompt._split_tags(text)
        self.assertIn("desk with a pen display", tags)
        for gone in ("easel", "canvases", "paint cart"):
            self.assertNotIn(gone, tags)
        # painting at the easel keeps it
        self.assertIn("easel", prompt("在画室画水彩"))

    def test_the_chat_selfie_looks_at_him(self):
        from astrbot_plugin_simlife_world.core.mixins.llm_tools import SELFIE_TAGS

        cooking = state("做小米粥（食材：小米；做法：小火熬）", "一楼·厨房")
        text = camera_prompt.build_anime_prompt(cooking, style_prompt="STYLE", extra_prompt=SELFIE_TAGS + ", 比个耶")
        self.assertIn("looking at viewer", text)
        self.assertNotIn("looking down at the pan", text)
        negative = camera_prompt.negative_for(cooking, target="character", prompt=text, base="lowres")
        self.assertNotIn("looking at viewer", negative)

    def test_no_bag_at_home(self):
        home = state("看书", "一楼·客厅")
        text = camera_prompt.build_prompt(home, target="character", style_prompt="STYLE")[0]
        self.assertNotIn("bag", text)
        negative = camera_prompt.negative_for(home, target="character", prompt=text, base="lowres").split(", ")
        for tag in ("bag", "handbag", "backpack"):
            self.assertIn(tag, negative)

    def test_pajamas_as_the_schedule_names_them(self):
        hooded = prompt("关灯睡觉，鲸鱼连帽睡衣裹着被子", "二楼·卧室", at="23:40:00")
        self.assertIn("hooded whale pajamas", hooded)
        # a real photo showed her legs on top of the duvet: nothing below the collar is named in bed
        asleep = prompt("关灯睡觉，鲸鱼印花睡衣裹着被子", "二楼·卧室", at="23:40:00")
        for tag in ("barefoot", "pajama pants", "slippers"):
            self.assertNotIn(tag, asleep)
        self.assertIn("whale-print pajamas", asleep)
        evening = prompt("翻几页睡前读物", "二楼·卧室", at="22:30:00", sleepwear=True)
        self.assertIn("whale-print pajamas", evening)
        self.assertIn("slippers", evening)


if __name__ == "__main__":
    unittest.main()
