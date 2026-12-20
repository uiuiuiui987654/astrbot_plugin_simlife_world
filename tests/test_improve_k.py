"""Fix agent K: knowledge base (nicknames, unsure notes, ASCII words), living costs, shopping, backup.

The timelines below are copied from the live ``plans.json`` (2026-12-10 … 12-15).
"""

import asyncio
import json
import random
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import pytest

from astrbot_plugin_simlife_world.core import auto_backup, food, knowledge, migrations, model_usage, money, view_api
from astrbot_plugin_simlife_world.core.knowledge import Hit, KnowledgeBase
from astrbot_plugin_simlife_world.core.mixins.knowledge import KnowledgeMixin
from astrbot_plugin_simlife_world.core.models import TimelineItem
from astrbot_plugin_simlife_world.core.view_routes.context import RouteContext

NOW = datetime(2026, 12, 15, 21, 0)
CATALOG = Path(food.__file__).with_name("food_catalog.json")


def row(item_id, start, end, activity, location, state="available"):
    return {"id": item_id, "start": start, "end": end, "activity": activity, "location": location, "state": state}


# ---------------------------------------------------------------- living costs

DEC_11 = {"timeline": [
    row("t001", "00:00", "09:40", "裹着鲸鱼连帽连体睡衣睡着，被子拉到下巴，夜里阴冷，睡到自然醒", "二楼·卧室", "sleep"),
    row("t002", "09:40", "10:15", "起床洗漱，先灌一杯温水，把银白长发松松扎成低马尾，对着梳妆台的镜子看了看气色", "一楼·浴室"),
    row("t003", "10:15", "10:50", "做燕麦牛奶碗（食材：燕麦、牛奶；做法：燕麦下锅用牛奶小火煮到软稠，盛进碗里），坐在早餐桌前热热地吃", "一楼·厨房"),
    row("t004", "10:50", "11:15", "回衣帽间换好今天的运动活力风出门装，在全身镜前理了理外套领口，把发绳重新扎紧一点", "二楼·衣帽间"),
    row("t005", "11:15", "11:35", "坐公交去市区，中午想在外头吃一顿", "路上", "transit"),
    row("t006", "11:35", "11:55", "在菜市场补了鸡胸和香菇，又顺手挑了几个青椒", "菜市场", "social"),
    row("t007", "11:55", "12:40", "在食堂慢慢吃鲜虾云吞面，坐在靠里的位置，热汤喝下去整个人暖了", "食堂", "social"),
    row("t008", "12:40", "13:00", "坐公交回家，手里提着菜袋子", "路上", "transit"),
    row("t011", "14:40", "15:50", "在书房翻开散文集接着读，把喜欢的句子抄进手账，顺手写下今天去菜市场的事", "二楼·书房", "focus"),
    row("t014", "17:00", "17:40", "把冰箱里剩的菜热一热，简单解决晚餐", "一楼·厨房"),
    row("t015", "17:40", "18:20", "在餐厅慢慢吃完晚饭，配了一小碗米饭", "一楼·餐厅"),
    row("t016", "18:20", "19:10", "冲个热水澡洗头，把出门沾的冷气冲掉，浴室里水汽蒙蒙", "一楼·浴室"),
    row("t020", "21:50", "23:20", "翻出手账本把今天的事补完，写了两行明天想做的事，然后翻两页睡前读物", "二楼·书房"),
]}

DEC_10 = {"timeline": [
    row("t3", "10:15", "10:55", "做香菇鸡肉粥（食材：香菇、鸡胸、大米；做法：香菇切片、鸡胸切丁，和大米一起下锅慢熬到稠软），坐在早餐桌前热热地喝", "一楼·厨房"),
    row("t5", "11:20", "11:40", "坐公交去市区，中午想出门吃一顿", "路上", "transit"),
    row("t6", "11:40", "12:35", "在食堂慢慢吃寿司拼盘，坐在靠里的位置，一边吃一边看窗外灰灰的天", "食堂", "social"),
    row("t7", "12:35", "12:55", "顺路坐公交去杂货铺", "路上", "transit"),
    row("t8", "12:55", "13:20", "在杂货铺补上午餐肉和牛奶，又拿了一点南瓜，跟老板闲扯了两句这天冷得早", "杂货铺", "social"),
    row("t9", "13:20", "13:40", "提着袋子坐公交回家", "路上", "transit"),
    row("t21", "22:20", "23:00", "翻出手账本把今天出门吃的寿司和杂货铺的事补完，又写了两行明天想做的事", "二楼·书房"),
]}

DEC_12_SHOP = [
    row("t6", "11:45", "12:15", "在食堂慢慢吃番茄意面，坐在靠里的位置，把伞靠在椅边晾着", "食堂", "social"),
    row("t7~a", "12:15", "12:20", "撑着伞步行去超市", "路上", "transit"),
    row("t7", "12:20", "12:30", "顺路补了香蕉和一小袋燕麦", "路上"),
    row("t7~b", "12:30", "12:35", "撑着伞步行去超市", "路上", "transit"),
    row("t8", "12:35", "13:00", "在超市生鲜区挑香蕉，又在货架间慢慢逛了一圈，结账出门", "超市"),
    row("t9", "13:00", "13:20", "打伞坐公交回家，手里提着袋子", "路上", "transit"),
    row("t17", "18:40", "19:30", "冲个热水澡洗头，把出门沾的湿气冲掉，浴室里水汽蒙蒙", "一楼·浴室", "busy"),
]

DEC_15 = [
    row("t03", "10:20", "10:50", "烤了两片可颂，热了一盒牛奶，坐在早餐桌前慢慢吃", "一楼·厨房"),
    row("t05", "11:15", "11:30", "裹上厚外套围好围巾，下楼去玄关换鞋，拿钥匙出门", "一楼·玄关", "transit"),
    row("t06", "11:30", "11:55", "坐公交去市区，车窗上蒙着一层灰白的天光，风把路边旗子吹得直响", "路上", "transit"),
    row("t07", "11:55", "12:25", "在菜市场挑了一把青菜、两个土豆和一根玉米，又跟摊主问了问鱼头新不新鲜", "菜市场"),
    row("t08", "12:25", "13:10", "在食堂慢慢吃日式咖喱饭，坐在靠里的位置，把手捂在碗边暖和一下", "食堂"),
    row("t09", "13:10", "13:35", "提着菜袋坐公交回家，袋子里青菜轻轻晃", "路上", "transit"),
    row("t11", "14:20", "15:10", "在书房接着读上次没看完的那本书，读到喜欢的段落用钢笔抄了两句，又写了写今天去菜市场的见闻", "二楼·书房", "focus"),
    row("t15", "17:20", "18:05", "做鱼头豆腐汤（食材：鱼头、豆腐、姜、青菜；做法：鱼头煎一下，和豆腐姜片下砂锅慢炖，出锅前放一把青菜点盐），又热了一小碗米饭", "一楼·厨房"),
    row("t16", "18:05", "18:45", "在餐厅慢慢吃鱼头豆腐汤配米饭，热汤喝下去整个人暖起来", "一楼·餐厅"),
    row("t19", "20:20", "21:00", "翻出手账本把今天去菜市场和食堂的事补完，在旁边画了一小兜青菜和乱晃的树影", "二楼·书房", "focus"),
]


def charged(plan):
    return [(segment["key"], segment["kind"], segment["cost"]) for segment in money.expense_segments(plan)]


def test_dec_11_charges_each_meal_once_and_only_real_rides():
    # 线上那天扣了「出行、出行、出行、晚餐、晚餐、出行」：衣帽间、浴室都算了车费，食堂午饭没收，晚饭收了两次
    assert charged(DEC_11) == [
        ("t003", "breakfast", 8.0),
        ("t005", "transport", 2.0),
        ("t007", "lunch", 18.0),
        ("t008", "transport", 2.0),
        ("t014", "dinner", 22.0),
    ]


def test_dec_10_luncheon_meat_is_not_lunch_and_the_journal_is_not_a_ride():
    assert charged(DEC_10) == [
        ("t3", "breakfast", 8.0),
        ("t5", "transport", 2.0),
        ("t6", "lunch", 18.0),
        ("t7", "transport", 2.0),
        ("t9", "transport", 2.0),
    ]


def test_dec_12_checkout_and_shower_are_not_rides():
    assert charged({"timeline": DEC_12_SHOP}) == [("t6", "lunch", 18.0), ("t9", "transport", 2.0)]


def test_dec_15_leaving_through_the_hall_is_not_a_ride():
    assert charged({"timeline": DEC_15}) == [
        ("t03", "breakfast", 8.0),
        ("t06", "transport", 2.0),
        ("t08", "lunch", 18.0),
        ("t09", "transport", 2.0),
        ("t16", "dinner", 22.0),
    ]


def test_snacks_and_shopping_for_breakfast_are_not_meals():
    plan = {"timeline": [
        row("a", "15:00", "15:30", "窝在沙发上吃草莓看剧", "一楼·客厅"),
        row("b", "16:00", "16:30", "在超市买早餐面包和牛奶", "超市"),
        row("c", "16:40", "17:00", "爬坡骑得有点吃力", "路上"),
        row("d", "19:00", "19:30", "晚饭后在小区里散步消食", "小区"),
    ]}
    assert charged(plan) == []


def test_meal_settled_under_an_old_segment_key_is_not_charged_again(tmp_path):
    # 旧版按段收过 t015 的晚饭；新版把晚饭记在 t014 上，同一顿不能再收一次
    money.add(tmp_path, "p", 100, "零花钱", at=NOW)
    content = json.loads((tmp_path / "money.json").read_text(encoding="utf-8"))
    content["wallets"]["p"]["settled_expense_segments"] = ["2026-12-11::t003", "2026-12-11::t004", "2026-12-11::t015"]
    (tmp_path / "money.json").write_text(json.dumps(content, ensure_ascii=False), encoding="utf-8")
    evening = datetime(2026, 12, 11, 22, 0)  # settled that day: earlier days aren't re-billed by the new rules
    result = money.settle_expense_segments(tmp_path, "p", "2026-12-11", DEC_11, at=evening)
    assert result["amount"] == 2.0 + 18.0 + 2.0
    again = money.settle_expense_segments(tmp_path, "p", "2026-12-11", DEC_11, at=evening)
    assert again["skipped"]


def test_legacy_plans_without_locations_still_charge_by_keywords():
    plan = {"timeline": [
        {"id": "a", "start": "08:00", "end": "08:40", "activity": "地铁通勤"},
        {"id": "b", "start": "18:30", "end": "19:00", "activity": "骑单车回家"},
    ]}
    assert [segment["cost"] for segment in money.expense_segments(plan)] == [4.0, 1.5]


# ---------------------------------------------------------------- NaN money

def test_nan_never_reaches_the_wallet(tmp_path):
    money.add(tmp_path, "p", 10, "零花钱", at=NOW)
    money.add(tmp_path, "p", float("nan"), "x", at=NOW)
    money.add(tmp_path, "p", float("inf"), "x", at=NOW)
    assert money.balance(tmp_path, "p") == 10.0
    assert money.spend(tmp_path, "p", float("nan"), "x")["ok"] is False
    assert "NaN" not in (tmp_path / "money.json").read_text(encoding="utf-8")


def test_panel_give_refuses_nan(tmp_path):
    plugin = SimpleNamespace(data_dir=tmp_path, config={}, timezone=timezone.utc, _now=lambda: NOW)
    api = view_api.LifeViewAPI(plugin)
    for amount in ("nan", "inf", "-inf"):
        ctx = RouteContext(endpoint="wallet/give", method="POST", now=NOW, persona="p", params={},
                           payload={"persona": "p", "amount": amount})
        assert api._post_wallet_give(ctx)["ok"] is False
    assert money.balance(tmp_path, "p") == 0


# ---------------------------------------------------------------- knowledge: notes

@pytest.mark.parametrize("note", [
    "搜索结果对不上，看不出「黑的下场」在这里指什么。",
    "搜索结果里「小绿」有初萌嫩叶、厦大漳州校区公共自行车、漫画《鬼刀》人物等意思，但聊天里是在约人、聊装扮和牌运，看不出指哪个。不确定。",
    "「羊毛AI」指汇总免费AI大模型Token额度的“薅羊毛”信息，如DeepSeek、GPT等每日可领的免费额度。和聊天语境对不上，看不出群友喊它是为什么。",
    "「怡红」指《红楼梦》里贾宝玉的住所怡红院，贾宝玉因此得号「怡红公子」。聊天里的「Monika_怡红公子」就是用了这个别号。",
    "「柔情猫娘升级版TPE」是唤起品牌的一款成人用品（飞机杯），TPE指材质，升级版主打包裹感强、材质手感好、带香味。",
    "“居居”是网络用语，指“猪猪”，常用来卖萌或调侃。在你给的聊天里，它更像是一个群昵称或用户名的一部分。",
    "不确定",
])
def test_unsure_nickname_and_adult_notes_are_not_kept(note):
    assert knowledge.usable_summary(note) == ""


def test_good_notes_are_kept():
    note = "“十三面”指日本麻将里的“国士无双十三面”，是役满牌型。"
    assert knowledge.usable_summary(note) == note


def test_stored_unsure_notes_are_never_injected_and_migrated_away(tmp_path):
    payload = {"entries": [
        {"term": "黑的下场", "note": "搜索结果对不上，看不出「黑的下场」在这里指什么。", "used": 0},
        {"term": "雀魂", "note": "「雀魂」是一款免费的二次元日本麻将游戏。", "used": 2},
    ], "web_lookups": {}}
    (tmp_path / "knowledge.json").write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
    kb = KnowledgeBase(tmp_path)
    assert [entry.term for entry in kb.find_in("黑的下场，打雀魂吗")] == ["雀魂"]
    manifest = migrations.migrate_all(tmp_path, schemas={"knowledge.json": migrations.SCHEMAS["knowledge.json"]}, now=NOW)
    assert manifest["files"]["knowledge.json"]["status"] == "upgraded"
    stored = json.loads((tmp_path / "knowledge.json").read_text(encoding="utf-8"))
    assert [item["term"] for item in stored["entries"]] == ["雀魂"]
    assert stored["schema_version"] == 2
    assert list((tmp_path / migrations.BACKUP_DIR).glob("knowledge.json.v1.*.json"))


def test_new_knowledge_file_is_written_as_current_version(tmp_path):
    KnowledgeBase(tmp_path).put("雀魂", "一款麻将游戏", now=NOW)
    stored = json.loads((tmp_path / "knowledge.json").read_text(encoding="utf-8"))
    assert stored["schema_version"] == migrations.SCHEMAS["knowledge.json"].current


# ---------------------------------------------------------------- knowledge: matching

def kb_with(tmp_path, *terms):
    kb = KnowledgeBase(tmp_path)
    for term in terms:
        kb.put(term, f"{term} 的说明，写够六个字", now=NOW)
    return kb


def test_speaker_labels_never_match(tmp_path):
    kb = kb_with(tmp_path, "怡红", "dan杯不见九州同", "biao", "雀魂")
    chatter = "\n".join([
        "Monika_怡红公子#51693：今天好冷",
        "[5分钟前] dan杯不见九州同♂(刚买柔情：他不是美吗",
        "BIAO（人活着就是为了上吊）：今晚打雀魂吗",
    ])
    assert [entry.term for entry in kb.find_in(chatter)] == ["雀魂"]
    # someone calling her by that nickname is still about the nickname
    assert kb.find_in("Monika_怡红公子：怡红你说呢") == []
    assert kb.find_in("怡红你说呢", speakers=["Monika_怡红公子#51693"]) == []
    # a plain message keeps its leading word
    assert [entry.term for entry in kb.find_in("雀魂：新活动", transcript=False)] == ["雀魂"]


def test_ascii_terms_match_whole_words_only(tmp_path):
    kb = kb_with(tmp_path, "tm", "ow", "pro", "RTS", "3a")
    for text in ("这个html写错了", "I know how to download it now", "你在做什么project呢", "他starts了"):
        assert kb.find_in(text) == [], text
    assert [entry.term for entry in kb.find_in("打 ow 吗")] == ["ow"]
    assert [entry.term for entry in kb.find_in("玩RTS吗")] == ["RTS"]
    assert [entry.term for entry in kb.find_in("这是3a大作")] == ["3a"]


# ---------------------------------------------------------------- knowledge: learning

class Host(KnowledgeMixin):
    def __init__(self, data_dir):
        self.config = {"knowledge_settings": {"daily_web_lookups": 5}}
        self.data_dir = Path(data_dir)
        self.context = SimpleNamespace(get_config=lambda: {}, get_using_provider=lambda: None,
                                       get_provider_by_id=lambda _id: None)

    def _now(self):
        return NOW


def learned_in_background(host, terms, **kwargs):
    async def go():
        with patch.object(host, "_learn_term", AsyncMock(return_value=(None, ""))) as learn:
            host._learn_in_background(terms, **kwargs)
            await asyncio.gather(*getattr(host, "_learning_tasks", set()))
        return [call.args[0] for call in learn.await_args_list]

    return asyncio.run(go())


def test_nicknames_and_sentences_are_not_looked_up(tmp_path):
    host = Host(tmp_path)
    context = "Monika_怡红公子#51693：lamma / 终将成为帕鲁：雀魂今晚开不开"
    terms = ["怡红", "帕鲁", "雀魂", "搓的（指制作", "那得不少钱指的是什么"]
    assert learned_in_background(host, terms, context=context) == ["雀魂"]
    assert learned_in_background(host, ["居居痒痒嘟", "国士"], speakers=["居居痒痒嘟#5858"]) == ["国士"]


def test_parts_of_known_words_are_not_looked_up_again(tmp_path):
    host = Host(tmp_path)
    host._knowledge().put("柔情猫娘升级版", "一个桌宠游戏的升级版，写够六个字", now=NOW)
    assert learned_in_background(host, ["柔情猫娘", "十三面"]) == ["十三面"]


def test_unsure_lookup_is_not_repeated_for_a_week(tmp_path):
    host = Host(tmp_path)
    search = AsyncMock(return_value=([Hit("t", "https://x", "s")], ""))
    with patch.object(knowledge, "web_search", search), \
            patch.object(host, "_summarize_hits", AsyncMock(return_value="")):
        assert asyncio.run(host._learn_term("锁他", background=True))[0] is None
        entry, why = asyncio.run(host._learn_term("锁他", background=True))
        assert entry is None and "前几天查过" in why
        assert search.await_count == 1
        # him asking her to look it up still searches: it only didn't fit that group's talk
        asyncio.run(host._learn_term("锁他"))
    assert search.await_count == 2


def test_chatter_notes_skip_nicknames(tmp_path):
    host = Host(tmp_path)
    host._knowledge().put("怡红", "红楼梦里的怡红院，写够六个字", now=NOW)
    assert asyncio.run(host._knowledge_notes("Monika_怡红公子#51693：lamma")) == ""


def test_knowledge_calls_have_their_own_usage_label():
    assert model_usage.purpose_of("knowledge::qq:GroupMessage:1") == "查资料"


# ---------------------------------------------------------------- shopping and menu

def items(rows):
    return [TimelineItem(r["id"], r["start"], r["end"], r["activity"], r["location"], r["state"]) for r in rows]


def test_dec_15_only_the_market_visit_is_a_shopping_trip(tmp_path):
    system = food.FoodSystem(tmp_path, CATALOG)
    trips = system._shopping_trips("2026-12-15", items(DEC_15), list(food.DEFAULT_SHOPPING_SCENES))
    assert [trip["source_id"] for trip in trips] == ["t07"]
    names = system._extract_ingredients(system._trip_text(trips[0]), system.load_catalog(), system.load_inventory())
    assert {"青菜", "土豆", "玉米"} <= set(names)


def test_dec_12_supermarket_checkout_is_the_trip():
    trips = food.FoodSystem._shopping_trips("2026-12-12", items(DEC_12_SHOP), list(food.DEFAULT_SHOPPING_SCENES))
    assert [trip["source_id"] for trip in trips] == ["t8"]


def test_takeout_avoids_dishes_eaten_lately(tmp_path):
    system = food.FoodSystem(tmp_path, CATALOG)
    catalog = {"takeout": [{"name": "番茄意面"}, {"name": "鲜虾云吞面"}]}
    for seed in range(20):
        picked = system._pick_takeout(catalog, "午餐", food.DietRules(), random.Random(seed), set(), avoid={"番茄意面"})
        assert picked["name"] == "鲜虾云吞面"
    only = {"takeout": [{"name": "番茄意面"}]}
    assert system._pick_takeout(only, "午餐", food.DietRules(), random.Random(1), set(), avoid={"番茄意面"})["name"] == "番茄意面"


def test_menu_avoids_yesterdays_takeout(tmp_path):
    system = food.FoodSystem(tmp_path, CATALOG)
    target = datetime(2026, 12, 3).date()
    settings = {"home_cooked_min_per_day": 0, "home_cooked_max_per_day": 0, "takeout_max_per_day": 1}
    first = system.plan_day(target, "p", "", settings)
    out = next(meal for meal in first["meals"] if meal["source"] == "out")
    state = system.load_state()
    state["log"] = [{"date": "2026-12-02", "persona_id": "p", "meal": out["meal"], "dish": out["dish"], "source": "out"}]
    system.save_state(state)
    again = system.plan_day(target, "p", "", settings)
    assert next(meal for meal in again["meals"] if meal["source"] == "out")["dish"] != out["dish"]


def test_off_menu_home_cooking_uses_the_fridge(tmp_path):
    stock = [
        {"name": "豆腐", "quantity": 2, "unit": "块", "category": "豆制品"},
        {"name": "姜", "quantity": 1, "unit": "块", "category": "调味杂货"},
    ]
    (tmp_path / "fridge_inventory.json").write_text(
        json.dumps({"schema_version": 2, "ingredients": stock}, ensure_ascii=False), encoding="utf-8")
    system = food.FoodSystem(tmp_path, CATALOG)
    plan = SimpleNamespace(date="2026-12-15", revision="r1", has_schedule=True, timeline=tuple(items(DEC_15)))
    menu = {"meals": [
        {"meal": "早餐", "source": "simple", "dish": "", "ingredients": []},
        {"meal": "午餐", "source": "out", "dish": "日式咖喱饭", "ingredients": []},
        {"meal": "晚餐", "source": "simple", "dish": "", "ingredients": []},
    ]}
    result = system.apply_plan(plan, "p", menu, {"restock_from_shopping": False})
    assert result["consumed"] == ["鱼头豆腐汤"]
    consume = [entry for entry in system.load_state()["pending_stock"] if entry["kind"] == "consume"]
    assert [(entry["meal_slot"], entry["meal"]["ingredients"]) for entry in consume] == [("晚餐", ["豆腐", "姜"])]
    stored = system.load_state()["menus"]["2026-12-15::p"]["meals"]
    assert [(meal["meal"], meal["source"]) for meal in stored] == [("早餐", "simple"), ("午餐", "out"), ("晚餐", "home")]


# ---------------------------------------------------------------- backup

def test_backup_keeps_the_panel_interaction_history(tmp_path):
    (tmp_path / "money.json").write_text('{"wallets": {}}', encoding="utf-8")
    (tmp_path / "interactions").mkdir()
    (tmp_path / "interactions" / "history.json").write_text('{"items": [{"text": "摸摸头"}]}', encoding="utf-8")
    snapshot = auto_backup.take_daily(tmp_path, NOW)
    files = auto_backup.load(tmp_path, snapshot.name)
    assert files["interactions/history.json"] == {"items": [{"text": "摸摸头"}]}

    target = tmp_path / "restored"
    target.mkdir()
    restored, skipped = auto_backup.restore_files(target, {
        **files, "../x.json": {}, "interactions/../../x.json": {}, "interactions/other.json": {},
    })
    assert "interactions/history.json" in restored
    assert json.loads((target / "interactions" / "history.json").read_text(encoding="utf-8"))["items"]
    assert set(skipped) == {"../x.json", "interactions/../../x.json", "interactions/other.json"}
    assert not (tmp_path / "x.json").exists()
