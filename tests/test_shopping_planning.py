"""A player's grocery list reaches the existing planner and inventory flow."""

import json
from datetime import date, datetime, timedelta
from types import SimpleNamespace

from astrbot_plugin_simlife_world.core.generator import DailyPlanGenerator
from astrbot_plugin_simlife_world.core.models import DailyPlan, TimelineItem

DAY = date(2026, 11, 21)
QUEUED_AT = datetime(2026, 11, 20, 13)
PERSONA = SimpleNamespace(id="p", prompt="")
OTHER = SimpleNamespace(id="other", prompt="")
HEADING = "【玩家的待采购清单】"


def plan_for(*timeline):
    return DailyPlan(str(DAY), PERSONA.id, "", "", None, timeline, revision="r1")


def test_player_shopping_is_scoped_and_respects_settings(tmp_path):
    config = {"food_settings": {}}
    generator = DailyPlanGenerator(None, config, tmp_path)
    generator.food.change_shopping_requests("p", QUEUED_AT, add=["青柠"])
    generator.food.change_shopping_requests("other", QUEUED_AT, add=["迷迭香"])

    prompt, menu = generator._food_prompt(DAY, PERSONA)
    assert menu["meals"]
    shopping = prompt.split(HEADING, 1)[1]
    assert "青柠" in shopping and "迷迭香" not in shopping
    assert "超市" in shopping and "合并进那一趟" in shopping

    other_prompt, _ = generator._food_prompt(DAY, OTHER)
    assert "迷迭香" in other_prompt.split(HEADING, 1)[1]
    travel_prompt, travel_menu = generator._food_prompt(DAY, PERSONA, away=True)
    assert travel_menu is None and HEADING not in travel_prompt

    config["food_settings"]["include_shopping_list"] = False
    generic_prompt, _ = generator._food_prompt(DAY, PERSONA)
    assert "青柠" not in generic_prompt.split(HEADING, 1)[1]
    config["food_settings"]["restock_from_shopping"] = False
    assert HEADING not in generator._food_prompt(DAY, PERSONA)[0]
    assert generator.food.shopping_requests("p") == ["青柠"]


def test_shopping_only_plan_delivers_at_trip_end_and_avoids_prompting_later_days(tmp_path):
    settings = {"dynamic_menu_enable": False}
    generator = DailyPlanGenerator(None, {"food_settings": settings}, tmp_path)
    generator.food.change_shopping_requests("p", QUEUED_AT, add=["青柠"])
    prompt, menu = generator._food_prompt(DAY, PERSONA)
    assert HEADING in prompt
    assert menu == {"meals": []}

    skipped = plan_for(TimelineItem("paint", "00:00", "24:00", "在家画画", "书房"))
    assert generator.food.apply_plan(skipped, "p", menu, settings)["reason"] == "no_shopping_schedule"
    assert generator.food.shopping_requests("p") == ["青柠"]
    plan = plan_for(
        TimelineItem("home", "00:00", "17:30", "在家", "书房"),
        TimelineItem("shop", "17:30", "18:00", "去超市采购食材", "超市"),
        TimelineItem("read", "18:00", "24:00", "看书", "书房"),
    )
    (tmp_path / "plans.json").write_text(
        json.dumps({"plans": {f"{DAY}::p": plan.to_dict()}}, ensure_ascii=False), encoding="utf-8",
    )
    generator._apply_food_state(plan, PERSONA, menu)
    assert generator.food.latest_menu(DAY, "p") == {}
    assert HEADING not in generator._food_prompt(DAY + timedelta(days=1), PERSONA)[0]

    assert generator.food.settle(datetime(2026, 11, 21, 17, 59)) == 0
    assert "青柠" not in generator.food.load_inventory()
    assert generator.food.settle(datetime(2026, 11, 21, 18)) == 1
    assert generator.food.shopping_requests("p") == []
    assert "青柠" in generator.food.load_inventory()
