"""Furniture, decor, fridge, cooking, wishes, gifts and furniture interactions."""

from __future__ import annotations

import re
import uuid
from datetime import date
from math import isfinite

from astrbot.api import logger

from .. import her_name
from .. import (
    affection,
    cooking,
    custom_dish,
    furniture_slots,
    furniture_state,
    goods,
    home_art,
    home_change,
    home_decor,
    money,
    view_state,
)

from .context import RouteContext
from ..interaction import InteractionService, is_direct_chat
from ..jsonio import synchronized


class HomeRoutes:
    """Mixin for LifeViewAPI; expects ``self.plugin`` and ``self.plans_path``."""

    def _get_cooking_history(self, ctx: RouteContext) -> dict:
        """GET cooking/history"""
        items = cooking.history(self.plans_path.parent)
        return {"ok": True, "items": items[-10:]}

    def _get_home_items(self, ctx: RouteContext) -> dict:
        """GET home_items"""
        now = ctx.now
        persona = ctx.persona
        items, _ = view_state.load_home_items(self.plans_path, persona, now=now)
        states = furniture_state.live_states(self.plans_path, now=now)
        decorated = furniture_state.decorate_items(items, states, now=now)
        decorated += view_state.load_placed_items(self.plans_path, persona)
        target = str(persona or "").strip() or (view_state.active_persona(self.plans_path) or "")
        data_dir = self.plans_path.parent
        return {
            "ok": True,
            "items": decorated,
            # walls, floors and rugs she (or the owner) changed, and the last changes for the panel's list
            "surfaces": home_decor.surfaces(data_dir, target, now) if target else {},
            "changes": home_decor.history(data_dir, target) if target else [],
        }

    def _get_home_art(self, ctx: RouteContext) -> dict:
        """GET home_art: the real picture drawn for a frame she changed, when there is one."""
        persona = str(ctx.persona or "").strip() or (view_state.active_persona(self.plans_path) or "")
        item_id = str(ctx.params.get("item_id") or "").strip()
        image = home_art.load_image(self.plans_path.parent, persona, item_id) if persona and item_id else ""
        return {"ok": bool(image), "image": image}

    def _get_decor_items(self, ctx: RouteContext) -> dict:
        """GET decor/items"""
        persona = ctx.persona
        target_persona = str(persona or "").strip() or (
            view_state.active_persona(self.plans_path) or ""
        )
        base, _ = view_state.load_home_items(
            self.plans_path, apply_overrides=False
        )
        data_dir = self.plans_path.parent
        looks = home_decor.surfaces(data_dir, target_persona, ctx.now) if target_persona else {}
        rooms: list[str] = []
        for item in base:
            room = str(item.get("room") or "")
            if room and room not in rooms:
                rooms.append(room)
        return {
            "ok": True,
            "items": home_decor.describe(base, data_dir, target_persona),
            "surfaces": [
                {
                    "room": room, "part": part, "name": name,
                    "look": str(((looks.get(room) or {}).get(part) or {}).get("content") or ""),
                }
                for room in rooms
                for part, name in home_decor.SURFACES.items()
            ],
        }

    def _get_fridge(self, ctx: RouteContext) -> dict:
        """GET fridge"""
        now = ctx.now
        persona = ctx.persona
        food_system = self.plugin.plan_generator.food
        food_system.settle(now)
        fridge = view_state.load_fridge(self.plans_path)
        food_state = food_system.load_state()
        target_persona = persona or str(fridge.get("persona") or "")
        shopping = [
            item
            for item in (food_state.get("shopping") or [])
            if isinstance(item, dict)
            and (
                not target_persona
                or str(item.get("persona_id") or "") == target_persona
            )
        ]
        return {
            "ok": True,
            "ingredients": fridge["ingredients"],
            "updated_at": fridge["updated_at"],
            "menu": view_state.current_menu(
                self.plans_path, persona=persona, today=now.date()
            ),
            "shopping": shopping[-8:],
        }

    def _get_fridge_recipe(self, ctx: RouteContext) -> dict:
        """GET fridge/recipe"""
        recipe = view_state.pick_recipe(self.plans_path)
        if recipe:
            recipe.pop("source", None)
        return {"ok": recipe is not None, "recipe": recipe or {}}

    def _get_cooking_dishes(self, ctx: RouteContext) -> dict:
        """GET cooking/dishes"""
        food_system = self.plugin.plan_generator.food
        food_system.settle(ctx.now)
        settings = InteractionService.settings(self.plugin.config.get("interaction_settings"))
        food_settings = self.plugin.config.get("food_settings") or {}
        restock = cooking.shopping_requests_enabled(food_settings)
        requested, next_at = food_system.shopping_status(ctx.persona or "", ctx.now)
        return {
            "ok": True,
            **cooking.cooking_menu(food_system, reserve=settings["consume_ingredients"]),
            "shopping_requests": requested,
            "shopping_next_at": next_at,
            "can_request_shopping": bool(restock and ctx.persona),
            "scheduled_meals": food_system.cooking_meal_options(ctx.persona or "", ctx.now)
            if settings["consume_ingredients"] else [],
        }

    def _post_cooking_shopping(self, ctx: RouteContext) -> dict:
        """Add the recipe's current shortages to this persona's next shopping trip."""
        food_settings = self.plugin.config.get("food_settings") or {}
        settings = InteractionService.settings(self.plugin.config.get("interaction_settings"))
        return cooking.change_recipe_shopping(
            self.plugin.plan_generator.food, str(ctx.actual["persona"]), ctx.now,
            dish=str(ctx.payload.get("dish") or "").strip(),
            remove=str(ctx.payload.get("remove") or "").strip(),
            allow_add=cooking.shopping_requests_enabled(food_settings),
            reserve=settings["consume_ingredients"],
        )

    def _get_cooking_pantry(self, ctx: RouteContext) -> dict:
        """GET cooking/pantry：自制菜品能挑的食材、调料、做法，和已经存下的自制菜谱。"""
        food_system = self.plugin.plan_generator.food
        data = custom_dish.pantry(food_system)
        data["saved"] = [
            {key: dish.get(key) for key in ("name", "ingredients", "seasonings", "method", "description")}
            for dish in custom_dish.saved(self.plans_path.parent)
        ]
        data["limits"] = {
            "ingredients": custom_dish.MAX_INGREDIENTS,
            "seasonings": custom_dish.MAX_SEASONINGS,
            "note": custom_dish.NOTE_LIMIT,
        }
        return {"ok": True, **data}

    def _post_cooking_custom_delete(self, ctx: RouteContext) -> dict:
        """POST cooking/custom_delete {name}：删掉一道存下的自制菜谱。"""
        name = str(ctx.payload.get("name") or "").strip()
        if not name:
            return {"ok": False, "error": "没有指定要删的菜"}
        if not custom_dish.remove(self.plans_path.parent, name):
            return {"ok": False, "error": "没有找到这道自制菜"}
        return {"ok": True, "name": name}

    def _get_item_wishes(self, ctx: RouteContext) -> dict:
        """GET item_wishes"""
        # 面板第一次加载时还不知道人格；和家具、装修一样退回当前人格，否则存下的心愿全被滤掉
        persona = ctx.persona or view_state.active_persona(self.plans_path) or None
        wishes = view_state.load_wishes(self.plans_path)
        wishes = [
            w for w in wishes if not w.get("persona") or w["persona"] == persona
        ]
        return {"ok": True, "wishes": wishes}

    def _get_interact(self, ctx: RouteContext) -> dict:
        """GET interact"""
        params = ctx.params
        request_id = str(params.get("id") or "")
        if not re.fullmatch(r"it-[A-Za-z0-9-]{6,80}", request_id):
            return {"ok": False, "error": "无效的互动标识"}
        response = view_state.load_interaction_response(
            self.plans_path, request_id
        )
        if response:
            response = {
                key: response[key]
                for key in (
                    "id",
                    "ok",
                    "status",
                    "speech",
                    "reply",
                    "text",
                    "dish",
                    "error",
                    "rejected",
                    "affection_action",
                    "affection_points",
                    "score",
                    "required",
                    "created_at",
                    "handled_at",
                    "finished_at",
                )
                if key in response
            }
        return {"ok": True, "pending": response is None, "response": response}

    def _get_furniture_slots(self, ctx: RouteContext) -> dict:
        """GET furniture_slots"""
        params = ctx.params
        target_persona = str(params.get("persona") or "").strip() or (
            view_state.active_persona(self.plans_path) or ""
        )
        item_query = str(params.get("item") or "").strip()
        catalog_item = goods.find_goods(item_query) if item_query else None
        slots = furniture_slots.describe_slots(
            self.plans_path.parent,
            target_persona,
            goods=catalog_item,
            room=str(params.get("room") or "").strip(),
        )
        return {
            "ok": True,
            "slots": slots,
            "installable": bool(catalog_item and catalog_item.get("installable")),
        }

    def _post_decor(self, ctx: RouteContext) -> dict:
        """POST decor/place/decor/store/decor/reset"""
        endpoint = ctx.endpoint
        payload = ctx.payload
        persona = ctx.persona
        target_persona = str(persona or "").strip() or (
            view_state.active_persona(self.plans_path) or ""
        )
        if not target_persona:
            return {"ok": False, "error": "缺少人格"}
        item_id = str(
            payload.get("item_id") or payload.get("id") or ""
        ).strip()
        if endpoint == "decor/look":
            return self._post_decor_look(ctx, target_persona, item_id)
        if endpoint == "decor/reset":
            return home_decor.reset(
                self.plans_path.parent, target_persona, item_id
            )
        base, _ = view_state.load_home_items(
            self.plans_path, apply_overrides=False
        )
        valid_ids = {str(item.get("id") or "") for item in base}
        if not item_id or item_id not in valid_ids:
            return {"ok": False, "error": "没有这件家具"}
        if endpoint == "decor/store":
            return home_decor.store(
                self.plans_path.parent, target_persona, item_id
            )
        return home_decor.place(
            self.plans_path.parent,
            target_persona,
            item_id,
            str(payload.get("room") or ""),
            payload.get("x"),
            payload.get("y"),
            facing=str(payload.get("facing") or "S"),
        )

    def _post_decor_look(self, ctx: RouteContext, persona: str, item_id: str) -> dict:
        """POST decor/look: the owner changes what a frame shows, or the colour of a piece, a wall, a floor.

        The same hand she uses from the chat (``home_change.apply``), so she is told about it the
        same way; it happens at once, wherever she is.
        """
        payload = ctx.payload
        base, _ = view_state.load_home_items(self.plans_path, apply_overrides=False)
        part = str(payload.get("part") or "").strip()
        room = str(payload.get("room") or "").strip()
        if part:
            if part not in home_decor.SURFACES or room not in {str(item.get("room") or "") for item in base}:
                return {"ok": False, "error": "没有这个房间或这个部位"}
            target = f"{room}的{home_decor.SURFACES[part]}"
        elif item_id in {str(item.get("id") or "") for item in base}:
            target = item_id
        else:
            return {"ok": False, "error": "没有这件家具"}
        reset = bool(payload.get("reset"))
        content = " ".join(str(payload.get("content") or "").split())[: home_art.MAX_CONTENT]
        if not reset and not content:
            return {"ok": False, "error": "先写上要换成什么"}
        result = home_change.apply(
            self.plans_path.parent, persona, base,
            target=target, action="恢复原样" if reset else "换内容", content=content,
            room=room if part else "", now=ctx.now, by="主人",
        )
        if not result.get("ok"):
            # the message is written for her; the first sentence is enough for the panel
            return {"ok": False, "error": str(result.get("message") or "没改成").split("。")[0]}
        answer = {"ok": True, "message": str(result.get("summary") or "改好了"), "item_id": result.get("item_id") or ""}
        if result.get("picture") and not reset:
            answer["_draw"] = {"persona": persona, "item_id": str(result.get("item_id") or ""), "look": result.get("look") or {}}
        return answer

    def _post_interact(self, ctx: RouteContext) -> dict:
        """POST interact"""
        actual = ctx.actual
        now = ctx.now
        payload = ctx.payload
        settings = InteractionService.settings(self.plugin.config.get("interaction_settings"))
        if not settings["enable"]:
            return {"ok": False, "error": "即时互动已关闭，请在插件设置中开启"}
        if not settings["allow_user_chat"] and is_direct_chat(payload):
            return {"ok": False, "error": "观察窗对话已关闭"}
        safe_payload = dict(payload, persona=actual["persona"])
        interaction = view_state.build_interaction_request(
            self.plans_path, safe_payload, now=now
        )
        view_state.write_interaction_request(self.plans_path, interaction)
        return {"ok": True, "id": interaction["id"]}

    def _post_use_item(self, ctx: RouteContext) -> dict:
        """POST use_item"""
        actual = ctx.actual
        now = ctx.now
        payload = ctx.payload
        result = goods.use_item(
            self.plans_path.parent,
            actual["persona"],
            str(payload.get("item") or payload.get("id") or ""),
            at=now,
        )
        return result

    def _post_place_item(self, ctx: RouteContext) -> dict:
        """POST place_item"""
        actual = ctx.actual
        payload = ctx.payload
        result = money.place_possession(
            self.plans_path.parent,
            actual["persona"],
            str(payload.get("item") or payload.get("id") or ""),
            str(payload.get("room") or ""),
            x=payload.get("x"),
            y=payload.get("y"),
            slot_id=str(payload.get("slot_id") or ""),
            auto_slot=bool(payload.get("auto_slot")),
            z_cm=payload.get("z_cm"),
            surface_id=str(payload.get("surface_id") or ""),
        )
        return result

    def _post_item_wish(self, ctx: RouteContext) -> dict:
        """POST item_wish"""
        action = ctx.action
        actual = ctx.actual
        item = ctx.item
        item_id = ctx.item_id
        now = ctx.now
        payload = ctx.payload
        if not item:
            return {"ok": False, "error": "请选择家具"}
        wish_date = str(payload.get("date") or now.date().isoformat())
        if date.fromisoformat(wish_date) < now.date():
            return {"ok": False, "error": "不能修改过去的安排"}
        wish_action = action or next(iter(item.get("actions", [])), "")
        updated_item = furniture_state.record_action(
            self.plans_path,
            item,
            wish_action,
            actual["persona"],
            now=now,
        )
        wish = {
            "date": wish_date,
            "id": item_id,
            "persona": actual["persona"],
            "room": item.get("room", ""),
            "name": item.get("name", item_id),
            "action": wish_action,
            "created_at": now.isoformat(timespec="seconds"),
        }
        wishes = [
            w
            for w in view_state.load_wishes(self.plans_path)
            if not (
                w.get("date") == wish_date
                and w.get("id") == item_id
                and w.get("action") == wish["action"]
                and w.get("persona") == actual["persona"]
            )
        ]
        wishes.append(wish)
        view_state.save_wishes(self.plans_path, wishes)
        return {
            "ok": True,
            "wish": wish,
            "item": updated_item,
            "message": furniture_state.action_message(
                item, wish_action, now=now
            ),
            "wishes": [
                w for w in wishes if w.get("persona") == actual["persona"]
            ],
        }

    @synchronized
    def _post_cooking_cook(self, ctx: RouteContext) -> dict:
        """POST cooking/cook"""
        now = ctx.now
        payload = ctx.payload
        dish_name = str(payload.get("dish") or "").strip()
        if not dish_name:
            return {"ok": False, "error": "请选择一道菜"}
        request_id = str(payload.get("request_id") or "").strip()
        if request_id and not re.fullmatch(r"cook-[A-Za-z0-9_-]{8,80}", request_id):
            return {"ok": False, "error": "无效的做饭请求编号"}
        meal_id = str(payload.get("meal_event_id") or "").strip()
        if meal_id and (not request_id or not re.fullmatch(r"[0-9a-f]{32}", meal_id)):
            return {"ok": False, "error": "无效的用餐日程编号或做饭请求"}
        previous = cooking.previous_result(self.plans_path.parent, request_id)
        if previous is not None:
            previous_meal = previous.get("scheduled_meal") or {}
            if (previous.get("dish", {}).get("name") != dish_name
                    or previous.get("taste", {}).get("score") != cooking.rate_taste(payload.get("score"))["score"]
                    or previous_meal.get("id", "") != meal_id
                    or (meal_id and previous_meal.get("persona") != ctx.persona)):
                return {"ok": False, "error": "做饭请求编号已用于另一份结果，请重新开始制作"}
            return previous
        settings = InteractionService.settings(self.plugin.config.get("interaction_settings"))
        food_system = self.plugin.plan_generator.food
        food_system.settle(now)
        scheduled_meal = None
        if meal_id:
            options = food_system.cooking_meal_options(ctx.persona or "", now) if settings["consume_ingredients"] else []
            scheduled_meal = next((meal for meal in options if meal["id"] == meal_id and meal["dish"] == dish_name), None)
            if scheduled_meal is None:
                return {"ok": False, "code": "meal_unavailable", "error": "该餐日程已变化或已结算，可以把这道菜单独保存。"}
        dishes = cooking.makeable_dishes(
            food_system, reserve=settings["consume_ingredients"],
        )
        dish = next(
            (
                entry
                for entry in dishes
                if str(entry.get("name") or "") == dish_name
            ),
            None,
        )
        if dish is None:
            return {
                "ok": False,
                "error": "这道菜现在做不了：冰箱里的食材不齐全",
            }
        taste = cooking.rate_taste(
            payload.get("score"), len(dish.get("ingredients") or [])
        )
        return cooking.finish_cook(self.plugin, dish, taste, now=now, request_id=request_id, scheduled_meal=scheduled_meal)

    @synchronized
    def _post_gift_dismiss(self, ctx: RouteContext) -> dict:
        """POST gift/dismiss"""
        actual = ctx.actual
        payload = ctx.payload
        action_id = str(payload.get("id") or "").strip()
        if not re.fullmatch(r"pa-[A-Za-z0-9_.-]{6,80}", action_id):
            return {"ok": False, "error": "无效的待处理标识"}
        visible = view_state.load_pending_actions(
            self.plans_path, str(actual.get("persona") or "")
        )
        if not any(
            str(action.get("id") or "") == action_id
            for action in visible
        ):
            return {"ok": False, "error": "这个待处理入口已经失效了"}
        action = view_state.pop_pending_action(
            self.plans_path, action_id
        )
        if not action:
            return {"ok": False, "error": "这个待处理入口已经失效了"}
        return {"ok": True, "id": action_id}

    def _remove_accepted_action(self, action_id: str) -> None:
        try:
            view_state.pop_pending_action(self.plans_path, action_id)
        except OSError:
            logger.warning("[模拟人生] 已提交的待处理入口清理失败 id=%s", action_id, exc_info=True)

    @synchronized
    def _post_gift_accept(self, ctx: RouteContext) -> dict:
        """POST gift/accept"""
        actual = ctx.actual
        now = ctx.now
        payload = ctx.payload
        if not (
            self.plugin.config.get("interaction_settings", {}) or {}
        ).get("enable", True):
            return {"ok": False, "error": "即时互动已关闭，无法递东西"}
        action_id = str(payload.get("id") or "").strip()
        if not re.fullmatch(r"pa-[A-Za-z0-9_.-]{6,80}", action_id):
            return {"ok": False, "error": "无效的递东西标识"}
        actual_persona = str(actual.get("persona") or "").strip()
        visible = view_state.load_pending_actions(self.plans_path, actual_persona)
        action = next((item for item in visible if item.get("id") == action_id), None)
        kind = str((action or {}).get("kind") or "gift")
        data_dir = self.plans_path.parent
        if action is None or kind in {"money", "wish"}:
            receipt = money.pending_action_receipt(data_dir, actual_persona, action_id)
            if receipt is not None:
                if action is not None:
                    self._remove_accepted_action(action_id)
                return receipt
        if action is None:
            return {"ok": False, "error": "这个入口已经失效了"}

        if kind == "wish":
            result = money.fulfill_goal(
                data_dir,
                actual_persona,
                at=now,
                pending_action_id=action_id,
                pending_wish=action,
            )
            if not result.get("ok"):
                if result.get("stale"):
                    self._remove_accepted_action(action_id)
                return result
            points, reason = 6, "实现愿望"
        elif kind == "money":
            try:
                amount = round(float(payload.get("amount", action.get("amount"))), 2)
            except (TypeError, ValueError, OverflowError):
                amount = 0.0
            if not isfinite(amount) or amount <= 0:
                return {"ok": False, "error": f"请填写要给{her_name.get()}的金额"}
            if amount > 100000:
                return {"ok": False, "error": "一次最多给 100000 元"}
            result = money.add(
                data_dir,
                actual_persona,
                amount,
                f"{her_name.get()}向主人要钱："
                + str(action.get("reason") or "没有说明理由"),
                kind="ask",
                at=now,
                pending_action_id=action_id,
            )
            points, reason = 2, "主人给了钱"
        else:
            return self._accept_pending_gift(ctx, action)

        self._remove_accepted_action(action_id)
        try:
            affection.add(data_dir, actual_persona, points, reason, now=now)
        except (OSError, ValueError, TypeError):
            logger.warning("[模拟人生] 钱包操作已提交，但好感更新失败 id=%s", action_id, exc_info=True)
        return {**result, "ok": True, "kind": kind, "label": str(action.get("label") or "")}

    def _accept_pending_gift(self, ctx: RouteContext, action: dict) -> dict:
        actual = ctx.actual
        action_id = action["id"]
        interaction_id = "it-gift-" + uuid.uuid5(uuid.NAMESPACE_URL, action_id).hex
        label = str(action.get("label") or f"把东西递给{her_name.get()}").strip()
        text = f"（{label}）喏，给你。"
        result = {"ok": True, "id": interaction_id, "text": text, "label": label}
        if view_state.interaction_was_queued(self.plans_path, interaction_id):
            self._remove_accepted_action(action_id)
            return result

        current = actual.get("now") or {}
        if current and str(current.get("kind") or "home") != "home":
            where = str(current.get("location") or "外面").strip()
            return {
                "ok": False,
                "error": f"{her_name.get()}现在在{where}，不在家；等她回来再递吧",
            }
        current_state = str((current or {}).get("state") or "").strip()
        current_activity = str((current or {}).get("activity") or "").strip()
        if current_state == "sleep" or "睡" in current_activity:
            return {
                "ok": False,
                "error": f"{her_name.get()}已经睡了，等她醒来再递吧",
            }
        gift_item = ""
        # "把浴巾递给小雨"; older saved buttons still end in the old built-in name
        found = re.match(r"^把(.+?)递给\S{1,12}$", label)
        if found:
            gift_item = found.group(1).strip()
        interaction = view_state.build_interaction_request(
            self.plans_path,
            {
                "kind": "chat",
                "text": text,
                "persona": actual["persona"],
                "action": "give",
                "item_name": gift_item,
                "gift_source": str(action.get("source") or ""),
            },
            now=ctx.now,
        )
        interaction["id"] = interaction_id
        view_state.write_interaction_request(self.plans_path, interaction)
        self._remove_accepted_action(action_id)
        return result

    @synchronized
    def _post_cooking_serve(self, ctx: RouteContext) -> dict:
        """POST cooking/serve"""
        actual = ctx.actual
        now = ctx.now
        payload = ctx.payload
        dish_name = str(payload.get("dish") or "").strip()
        if not dish_name:
            return {"ok": False, "error": "请选择做好的菜"}
        if not (
            self.plugin.config.get("interaction_settings", {}) or {}
        ).get("enable", True):
            return {
                "ok": False,
                "error": "即时互动已关闭，无法呼叫角色来吃饭",
            }
        cooking_id = str(payload.get("cooking_request_id") or "").strip()
        cooked = cooking.find_cook(self.plans_path.parent, dish_name, request_id=cooking_id)
        if cooked is None:
            return {"ok": False, "error": "找不到这份已完成的菜，请刷新做饭记录"}
        label = str(cooked.get("label") or "还行")
        interaction_payload = cooking.serve_interaction_payload(
            dish_name, label, persona=str(actual.get("persona") or "")
        )
        interaction = view_state.build_interaction_request(
            self.plans_path, interaction_payload, now=now
        )
        interaction["cooking_invitation"] = {
            "dish": dish_name, "request_id": str(cooked.get("request_id") or ""),
            "cooked_at": str(cooked.get("at") or ""),
        }
        view_state.write_interaction_request(
            self.plans_path, interaction
        )
        return {
            "ok": True,
            "id": interaction["id"],
            "text": interaction.get("text"),
            "dish": dish_name,
        }
