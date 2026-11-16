"""Authenticated APIs used by the embedded AstrBot plugin view."""

from __future__ import annotations

from dataclasses import replace

import asyncio
import json
from datetime import datetime

from astrbot.api import logger
from astrbot.api.web import request

from . import (
    camera_events,
    camera_photo,
    food,
    furniture_state,
    her_name,
    migrations,
    model_usage,
    persona_builder,
    schedule_edit,
    view_state,
)
from .view_routes.context import RouteContext
from .view_routes.home import HomeRoutes
from .view_routes.journal import JournalRoutes
from .view_routes.money import MoneyRoutes
from .view_routes.companion import CompanionRoutes
from .view_routes.reminders import ReminderRoutes
from .view_routes.setup import SetupRoutes
from .view_routes.system import SystemRoutes


RESTORE_ENDPOINTS = frozenset({"backup/restore", "backup/auto/restore"})


class LifeViewAPI(SystemRoutes, HomeRoutes, MoneyRoutes, JournalRoutes, SetupRoutes, ReminderRoutes, CompanionRoutes):
    """Connect the view to this plugin instance's state and interaction queue."""

    def __init__(self, plugin):
        self.plugin = plugin
        self.plans_path = plugin.data_dir / "plans.json"
        self.lock = asyncio.Lock()

    def register(self) -> None:
        """Register instance-bound routes behind AstrBot dashboard authentication.

        Returns:
            None.
        """
        self.plugin.context.register_web_api(
            "/astrbot_plugin_simlife_world/view/<path:endpoint>",
            self.handle,
            ["GET", "POST"],
            "SimLife World: home, furniture, wardrobe and interactions",
        )

    async def handle(self, endpoint: str):
        """Serve a validated scene read or explicit user interaction.

        Args:
            endpoint: View operation within the fixed route namespace.

        Returns:
            JSON data consumed by the dashboard bridge, without local paths.
        """
        endpoint = endpoint.strip("/")
        params = dict(request.query.items())
        payload = {}
        if request.method == "POST":
            try:
                raw = await request.body()
                limit = 8_000_000 if endpoint == "backup/restore" else 65536
                if len(raw) > limit:
                    return {"ok": False, "error": "请求过大"}
                payload = json.loads(raw.decode("utf-8"))
            except (ValueError, UnicodeError):
                return {"ok": False, "error": "请求内容必须是 JSON"}
            if not isinstance(payload, dict):
                return {"ok": False, "error": "请求内容必须是对象"}
        try:
            if endpoint == "camera/photo":
                return await self._camera_photo(payload)
            if endpoint == "setup/test" and request.method == "POST":
                return await self._setup_test_message(payload)
            if endpoint == "persona/generate" and request.method == "POST":
                return await self._persona_generate(payload)
            if endpoint == "persona/save" and request.method == "POST":
                return await self._persona_save(payload)
            if endpoint == "persona/current":
                return await self._persona_current()
            async with self.lock:
                result = await asyncio.to_thread(
                    self.dispatch, endpoint, request.method, params, payload
                )
                if (
                    endpoint in {"garage/drive", "garage/return"}
                    and isinstance(result, dict)
                    and result.get("ok")
                ):
                    await self._apply_garage_schedule(endpoint, payload, result)
                if endpoint in RESTORE_ENDPOINTS and isinstance(result, dict) and result.get("ok"):
                    await self._reload_after_restore()
                return result
        except (OSError, ValueError, TypeError):
            return {"ok": False, "error": "操作暂不可用，请稍后重试"}

    def _persona_provider(self):
        context = getattr(self.plugin, "context", None)
        if context is None:
            return None
        settings = (getattr(self.plugin, "config", {}) or {}).get("schedule_settings", {}) or {}
        chosen = str(settings.get("schedule_llm_provider") or "").strip()
        provider = context.get_provider_by_id(chosen) if chosen else None
        return provider or context.get_using_provider()

    async def _persona_generate(self, payload: dict) -> dict:
        """人格生成：按主人填的需求写一份适配本插件的人格设定。"""
        requirements = persona_builder.clean_requirements(payload)
        if requirements.get("existing") and str(payload.get("mode") or "keep") != "restructure":
            return await self._persona_keep(requirements)
        if not requirements.get("name"):
            return {"ok": False, "error": "先填她的名字" + ("（现有人格里没找到「你叫……」）" if requirements.get("existing") else "")}
        if len(requirements) < 3 and not requirements.get("existing"):
            return {"ok": False, "error": "再多写几项（性格、说话方式、对主人、对外人……），写得越具体越像"}
        provider = self._persona_provider()
        if provider is None:
            return {"ok": False, "error": "没有可用的聊天模型，请先在 AstrBot 里配置模型"}
        logger.info("[模拟人生] 生成人格 %s", persona_builder.summary_for_log(requirements))
        note = ""
        problem = "模型没有给出可用的结果"
        for _attempt in range(2):
            try:
                response = await model_usage.text_chat(
                    provider,
                    data_dir=getattr(self.plugin, "data_dir", None),
                    config=getattr(self.plugin, "config", {}) or {},
                    session_id="persona_builder::panel",
                    prompt=persona_builder.request_prompt(requirements) + note,
                    system_prompt=persona_builder.SYSTEM_PROMPT,
                )
                parts = persona_builder.parse_parts(str(getattr(response, "completion_text", "") or ""))
            except model_usage.DailyLimitReached as exc:
                return {"ok": False, "error": str(exc)}
            except ValueError as exc:
                problem = str(exc)
                note = f"\n\n上次的输出不能用（{problem}），这次严格按要求只输出那个 JSON 对象。"
                continue
            except Exception as exc:
                logger.warning("[模拟人生] 生成人格失败：%s", exc)
                return {"ok": False, "error": "调用模型失败，稍后再试"}
            return {
                "ok": True,
                "text": persona_builder.assemble(requirements, parts),
                "persona_id": persona_builder.persona_id_for(requirements["name"]),
            }
        return {"ok": False, "error": f"生成失败：{problem}，可以再点一次"}

    async def _persona_keep(self, requirements: dict) -> dict:
        """改写现有人格（保留原文）：只删和插件冲突的句子，再补上插件的规则。"""
        provider = self._persona_provider()
        if provider is None:
            return {"ok": False, "error": "没有可用的聊天模型，请先在 AstrBot 里配置模型"}
        note = ""
        problem = "模型没有给出可用的结果"
        for _attempt in range(2):
            try:
                response = await model_usage.text_chat(
                    provider,
                    data_dir=getattr(self.plugin, "data_dir", None),
                    config=getattr(self.plugin, "config", {}) or {},
                    session_id="persona_builder::panel",
                    prompt=persona_builder.keep_prompt(requirements["existing"]) + note,
                    system_prompt=persona_builder.KEEP_SYSTEM_PROMPT,
                )
                removals = persona_builder.parse_removals(str(getattr(response, "completion_text", "") or ""))
            except model_usage.DailyLimitReached as exc:
                return {"ok": False, "error": str(exc)}
            except ValueError as exc:
                problem = str(exc)
                note = f"\n\n上次的输出不能用（{problem}），这次只输出那个 JSON 对象。"
                continue
            except Exception as exc:
                logger.warning("[模拟人生] 改写人格失败：%s", exc)
                return {"ok": False, "error": "调用模型失败，稍后再试"}
            text, removed, missed = persona_builder.keep_original(requirements, removals)
            return {
                "ok": True,
                "text": text,
                "persona_id": persona_builder.persona_id_for(requirements.get("name") or ""),
                "removed": removed,
                "missed": missed,
            }
        return {"ok": False, "error": f"改写失败：{problem}，可以再点一次"}

    async def _persona_current(self) -> dict:
        """The persona AstrBot uses now, to rewrite it for the plugin."""
        try:
            persona = await self.plugin.personas.resolve(None)
        except Exception as exc:
            logger.warning("[模拟人生] 读取当前人格失败：%s", exc)
            return {"ok": False, "error": "读不到当前人格"}
        text = str(getattr(persona, "prompt", "") or "").strip()
        if not text:
            return {"ok": False, "error": "当前没有设置人格"}
        return {
            "ok": True,
            "persona_id": str(getattr(persona, "id", "") or ""),
            "text": text[: persona_builder.EXISTING_LIMIT],
            "name": her_name.from_prompt(text),
            "owner_title": persona_builder.owner_title_from(text),
        }

    async def _persona_save(self, payload: dict) -> dict:
        """把生成的人格存成 AstrBot 的新人格（只新建，不覆盖已有的）。"""
        text = str(payload.get("text") or "").strip()
        persona_id = persona_builder.persona_id_for(str(payload.get("persona_id") or ""))
        if len(text) < 50:
            return {"ok": False, "error": "人格内容太短，先生成一份"}
        manager = getattr(getattr(self.plugin, "context", None), "persona_manager", None)
        if manager is None or not callable(getattr(manager, "create_persona", None)):
            return {"ok": False, "error": "这个版本的 AstrBot 不支持从插件新建人格，请复制后到 AstrBot 的人格设置里新建"}
        try:
            await manager.create_persona(persona_id=persona_id, system_prompt=text, begin_dialogs=[])
        except ValueError as exc:
            if "exist" in str(exc).lower():
                return {"ok": False, "error": f"已经有叫「{persona_id}」的人格了，换个名字再存"}
            return {"ok": False, "error": str(exc)}
        except Exception as exc:
            logger.warning("[模拟人生] 保存人格失败：%s", exc)
            return {"ok": False, "error": "保存失败，请复制后到 AstrBot 的人格设置里新建"}
        logger.info("[模拟人生] 已新建人格 %s", persona_id)
        return {"ok": True, "persona_id": persona_id}
    async def _reload_after_restore(self) -> None:
        """Bring restored files up to date and drop the in-memory copies they replaced."""
        plugin = self.plugin
        try:
            data_dir = self.plans_path.parent
            version = str(migrations.load_manifest(data_dir).get("plugin_version") or "")
            await asyncio.to_thread(migrations.migrate_all, data_dir, plugin_version=version)
            for owner in (getattr(plugin, "storage", None), getattr(plugin, "long_term", None)):
                if owner is not None:
                    await owner.load()
        except Exception as exc:
            logger.warning("[模拟人生] 恢复后重新载入数据失败，重启插件后生效：%s", exc)

    async def _camera_photo(self, payload: dict) -> dict:
        """观察窗相机：把用户拍到的目标交给万象画卷生成照片。"""
        now = datetime.now(self.plugin.timezone)
        try:
            food.settle_due(self.plugin.data_dir, now)
        except Exception:
            logger.debug("[模拟人生] 冰箱结算失败", exc_info=True)
        persona = str(payload.get("persona") or "").strip() or None
        state = view_state.build_state(self.plans_path, persona, now=now)
        if not isinstance(state, dict) or state.get("ok") is False:
            return {"ok": False, "error": "现在没有可拍到的状态"}
        target = str(payload.get("target") or "room").strip()
        valid_targets = {
            camera_photo.TARGET_CHARACTER,
            camera_photo.TARGET_ITEM,
            camera_photo.TARGET_ROOM,
        }
        if target not in valid_targets:
            return {"ok": False, "error": "无效的拍照目标"}
        item = None
        items, _ = view_state.load_home_items(self.plans_path)
        items = items + view_state.load_placed_items(self.plans_path, persona)
        if target == camera_photo.TARGET_ITEM:
            item_id = str(payload.get("item_id") or "").strip()
            if not item_id:
                return {"ok": False, "error": "没有选中家具"}
            item = next(
                (
                    entry
                    for entry in items
                    if str(entry.get("id") or "") == item_id
                ),
                None,
            )
            if item is None:
                return {"ok": False, "error": "没有找到这件家具"}
        persona_visual = ""
        try:
            resolved = await self.plugin.personas.resolve(None)
            persona_visual = camera_photo.persona_visual_from_prompt(
                str(getattr(resolved, "prompt", "") or "")
            )
        except Exception:
            logger.debug("[模拟人生] _camera_photo 出错，已忽略", exc_info=True)
            persona_visual = ""
        result = await camera_photo.generate(
            self.plugin,
            state,
            target=target,
            item=item,
            home_items=items,
            persona_visual=persona_visual,
        )
        if isinstance(result, dict) and result.get("ok"):
            resolved_persona = str(
                persona or state.get("persona") or ""
            ).strip()
            if not resolved_persona:
                try:
                    resolved_persona = (await self.plugin.personas.resolve(None)).id
                except Exception:
                    logger.debug("[模拟人生] _camera_photo 出错，已忽略", exc_info=True)
                    resolved_persona = ""
            if resolved_persona:
                event = None
                try:
                    event = camera_events.record(
                        self.plans_path.parent,
                        resolved_persona,
                        target,
                        str(result.get("caption") or ""),
                        item_name=str((item or {}).get("name") or ""),
                        now=now,
                    )
                except Exception:
                    logger.debug("[模拟人生] _camera_photo 出错，已忽略", exc_info=True)
                    event = None
                if event:
                    handler = getattr(self.plugin, "react_to_camera", None)
                    if callable(handler):
                        try:
                            asyncio.create_task(
                                handler(resolved_persona, event)
                            )
                        except Exception:
                            logger.debug("[模拟人生] _camera_photo 出错，已忽略", exc_info=True)
        return result

    async def _apply_garage_schedule(
        self, endpoint: str, payload: dict, result: dict
    ) -> None:
        """把车库出发/回家写进当天时间线，避免车库与日程各说各的。"""
        try:
            persona = str(
                payload.get("persona")
                or (result.get("garage") or {}).get("persona")
                or ""
            ).strip()
            if not persona:
                return
            now = self.plugin._now()
            date_str = now.date().isoformat()
            plan = self.plugin.storage.get_plan(date_str, persona)
            if plan is None:
                logger.info(
                    "[模拟人生] 车库行程未写入日程：%s 当天没有日程", persona
                )
                return
            if endpoint == "garage/drive":
                trip = (result.get("garage") or {}).get("trip") or {}
                destination = str(trip.get("destination") or "").strip()
                if not destination:
                    return
                driver = str(trip.get("driver") or "self")
                activity = (
                    f"主人开车载她去{destination}"
                    if driver == "master"
                    else f"载他去{destination}"
                )
                updated = schedule_edit.insert_garage_trip(
                    plan, trip, now, activity=activity
                )
            else:
                trip = result.get("trip") or {}
                updated = schedule_edit.insert_garage_return(
                    plan, trip, now
                )
            key = self.plugin.storage.plan_key(date_str, persona)
            self.plugin.storage.plans[key] = updated
            await self.plugin.storage.save_plans()
        except (OSError, ValueError, TypeError) as exc:
            logger.warning("[模拟人生] 车库行程写入日程失败: %s", exc)
        except Exception as exc:
            logger.warning("[模拟人生] 车库行程写入日程异常: %s", exc)

    def dispatch(self, endpoint: str, method: str, params: dict, payload: dict) -> dict:
        """Read only this instance and enqueue explicitly requested interactions.

        Args:
            endpoint: Validated operation name.
            method: Request method.
            params: Query string values.
            payload: JSON object for a user initiated operation.

        Returns:
            A view response without configuration secrets or filesystem paths.
        """
        now = datetime.now(self.plugin.timezone)
        persona = (
            str(params.get("persona") or payload.get("persona") or "").strip() or None
        )
        ctx = RouteContext(
            endpoint=endpoint, method=method, now=now, persona=persona, params=params, payload=payload
        )
        if method == "GET":
            if endpoint == "integrations":
                return self._get_integrations(ctx)
            if endpoint == "trips":
                return self._get_trips(ctx)
            if endpoint == "backup":
                return self._get_backup(ctx)
            if endpoint == "backup/auto":
                return self._get_backup_auto(ctx)
            if endpoint == "state":
                return self._get_state(ctx)
            if endpoint == "cooking/history":
                return self._get_cooking_history(ctx)
            if endpoint == "recent_activity":
                return self._get_recent_activity(ctx)
            if endpoint == "home_items":
                return self._get_home_items(ctx)
            if endpoint == "decor/items":
                return self._get_decor_items(ctx)
            if endpoint == "fridge":
                return self._get_fridge(ctx)
            if endpoint == "fridge/recipe":
                return self._get_fridge_recipe(ctx)
            if endpoint == "cooking/dishes":
                return self._get_cooking_dishes(ctx)
            if endpoint == "item_wishes":
                return self._get_item_wishes(ctx)
            if endpoint == "interact":
                return self._get_interact(ctx)
            if endpoint == "wallet":
                return self._get_wallet(ctx)
            if endpoint == "garage":
                return self._get_garage(ctx)
            if endpoint == "memory":
                return self._get_memory(ctx)
            if endpoint == "diagnostics":
                return self._get_diagnostics(ctx)
            if endpoint == "shop":
                return self._get_shop(ctx)
            if endpoint == "furniture_slots":
                return self._get_furniture_slots(ctx)
            if endpoint == "weekly":
                return self._get_weekly(ctx)
            if endpoint == "diary":
                return self._get_diary(ctx)
            if endpoint == "book":
                return self._get_book(ctx)
            if endpoint == "ping":
                return self._get_ping(ctx)
            if endpoint == "reminders":
                return self._get_reminders(ctx)
            if endpoint == "companion":
                return self._get_companion(ctx)
            if endpoint == "reminders/export":
                return self._get_reminders_export(ctx)
            if endpoint == "setup":
                return self._get_setup(ctx)
        elif method == "POST":
            if endpoint == "backup/restore":
                return self._post_backup_restore(ctx)
            if endpoint == "backup/auto/restore":
                return self._post_backup_auto_restore(ctx)
            if endpoint == "notice/dismiss":
                return self._post_notice_dismiss(ctx)
            if endpoint == "companion":
                return self._post_companion(ctx)
            if endpoint == "reminders/close":
                return self._post_reminders_close(ctx)
            if endpoint == "reminders/special_days":
                return self._post_reminders_special_days(ctx)
            if endpoint == "reminders/profile/add":
                return self._post_reminders_profile_add(ctx)
            if endpoint == "reminders/profile/remove":
                return self._post_reminders_profile_remove(ctx)
            if endpoint == "reminders/people/remove":
                return self._post_reminders_people_remove(ctx)
            if endpoint == "reminders/routine/remove":
                return self._post_reminders_routine_remove(ctx)
            if endpoint == "reminders/forget_all":
                return self._post_reminders_forget_all(ctx)
            if endpoint == "setup/preset":
                return self._post_setup_preset(ctx)
            if endpoint == "setup/done":
                return self._post_setup_done(ctx)
            if endpoint == "wallet/goal/clear":
                return self._post_wallet_goal_clear(ctx)
            if params.get("time") or payload.get("preview"):
                return {"ok": False, "error": "时间预览只供查看，请回到当前时间再互动"}
            if endpoint == "garage/drive":
                return self._post_garage_drive(ctx)
            if endpoint == "garage/return":
                return self._post_garage_return(ctx)
            if endpoint == "garage/refuel":
                return self._post_garage_refuel(ctx)
            if endpoint == "wallet/give":
                return self._post_wallet_give(ctx)
            if endpoint in {"decor/place", "decor/store", "decor/reset"}:
                return self._post_decor(ctx)
            if endpoint == "book/progress":
                return self._post_book_progress(ctx)
            actual = view_state.build_state(self.plans_path, persona, now=now)
            if not actual.get("ok") or not actual.get("is_today"):
                return {"ok": False, "error": "请先生成所选人格今天的日程"}
            if endpoint == "wallet/goal":
                return self._post_wallet_goal(replace(ctx, actual=actual))
            if endpoint == "affection/nickname":
                return self._post_affection_nickname(replace(ctx, actual=actual))
            current = actual.get("now") or {}
            items, _ = view_state.load_home_items(self.plans_path)
            states = furniture_state.live_states(self.plans_path, now=now)
            items = furniture_state.decorate_items(items, states, now=now)
            items += view_state.load_placed_items(
                self.plans_path, actual.get("persona")
            )
            item_id = str(payload.get("item_id") or "").strip()
            item = next((i for i in items if str(i.get("id")) == item_id), None)
            if item_id and not item:
                return {"ok": False, "error": "未知家具"}
            action = str(payload.get("action") or "").strip()
            if item and action and action not in item.get("actions", []):
                return {"ok": False, "error": "未知家具动作"}
            if item and current.get("kind") != "home":
                return {"ok": False, "error": "角色正在外面，回家后才能使用家具"}
            if endpoint == "interact":
                return self._post_interact(replace(ctx, actual=actual))
            if endpoint == "shop/buy":
                return self._post_shop_buy(replace(ctx, actual=actual, item=item, item_id=item_id))
            if endpoint == "use_item":
                return self._post_use_item(replace(ctx, actual=actual))
            if endpoint == "book/note":
                return self._post_book_note(replace(ctx, actual=actual))
            if endpoint == "book/note/delete":
                return self._post_book_note_delete(replace(ctx, actual=actual))
            if endpoint == "place_item":
                return self._post_place_item(replace(ctx, actual=actual))
            if endpoint == "item_wish":
                return self._post_item_wish(replace(ctx, action=action, actual=actual, item=item, item_id=item_id))
            if endpoint == "cooking/cook":
                return self._post_cooking_cook(ctx)
            if endpoint == "gift/dismiss":
                return self._post_gift_dismiss(replace(ctx, action=action, actual=actual))
            if endpoint == "gift/accept":
                return self._post_gift_accept(replace(ctx, action=action, actual=actual, current=current))
            if endpoint == "cooking/serve":
                return self._post_cooking_serve(replace(ctx, actual=actual))
        return {"ok": False, "error": "未知视图操作"}
