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
    cooking,
    food,
    furniture_state,
    her_name,
    kitchen_store,
    custom_dish,
    migrations,
    model_usage,
    money,
    persona_builder,
    schedule_edit,
    view_state,
    weather_override,
)
from .view_routes.context import RouteContext
from .view_routes.home import HomeRoutes
from .view_routes.journal import JournalRoutes
from .view_routes.money import MoneyRoutes
from .view_routes.companion import CompanionRoutes
from .view_routes.reminders import ReminderRoutes
from .view_routes.setup import SetupRoutes
from .view_routes.system import SystemRoutes
from .view_routes.tomorrow import ENDPOINTS as TOMORROW_ENDPOINTS, REWRITE_ENDPOINT, TomorrowRoutes


RESTORE_ENDPOINTS = frozenset({"backup/restore", "backup/auto/restore"})


class LifeViewAPI(SystemRoutes, HomeRoutes, MoneyRoutes, JournalRoutes, SetupRoutes, ReminderRoutes, CompanionRoutes, TomorrowRoutes):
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
            if endpoint == "cooking/custom" and request.method == "POST":
                return await self._cooking_custom(payload)
            if endpoint in RESTORE_ENDPOINTS:
                async with self.lock:
                    return await self._restore_holding_storage(endpoint, request.method, params, payload)
            if endpoint == REWRITE_ENDPOINT and request.method == "POST":
                # 重排今天要等模型，期间不占着面板的锁
                return await self._tomorrow_rewrite(params, payload)
            if endpoint in TOMORROW_ENDPOINTS:
                # 日程控制台改的是内存里的日程要求，要在事件循环上存盘
                async with self.lock:
                    return await self._tomorrow(endpoint, request.method, params, payload)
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
                draw = result.pop("_draw", None) if isinstance(result, dict) else None
                if draw:
                    await self._draw_changed_art(draw)
                return result
        except (money.WalletDataError, cooking.RecipeDataError, kitchen_store.KitchenDataError,
                view_state.PendingActionDataError) as exc:
            return {"ok": False, "error": str(exc)}
        except (OSError, ValueError, TypeError):
            return {"ok": False, "error": "操作暂不可用，请稍后重试"}

    async def _draw_changed_art(self, draw: dict) -> None:
        """The owner swapped a picture in the panel: have the drawing service paint it, as for her swaps."""
        try:
            persona = await self.plugin.personas.resolve_id(str(draw.get("persona") or ""))
            self.plugin._draw_home_art_later(persona, str(draw.get("item_id") or ""), draw.get("look") or {})
        except Exception:
            logger.debug("[模拟人生] 面板里换的画没交给绘图服务，继续用手绘的样子", exc_info=True)

    def _panel_provider(self, *keys: str):
        """The first model named in ``schedule_settings`` under ``keys``, else AstrBot's current one."""
        context = getattr(self.plugin, "context", None)
        if context is None:
            return None
        settings = (getattr(self.plugin, "config", {}) or {}).get("schedule_settings", {}) or {}
        for key in keys:
            chosen = str(settings.get(key) or "").strip()
            provider = context.get_provider_by_id(chosen) if chosen else None
            if provider:
                return provider
        return context.get_using_provider()

    def _persona_provider(self):
        return self._panel_provider("schedule_llm_provider")

    async def _cooking_custom(self, payload: dict) -> dict:
        """自制菜品：按玩家挑的食材、调料和做法，让 AI 想出一道菜并存成菜谱。"""
        food_system = self.plugin.plan_generator.food
        selection, problem = custom_dish.check(food_system, payload)
        if selection is None:
            return {"ok": False, "error": problem}
        provider = self._panel_provider("interaction_llm_provider", "schedule_llm_provider")
        if provider is None:
            return {"ok": False, "error": "没有可用的聊天模型，请先在 AstrBot 里配置模型"}
        data_dir = self.plans_path.parent
        cuisines = [
            str(name).strip() for name in food_system.load_catalog().get("cuisines", [])
            if isinstance(name, str) and name.strip()
        ]
        taken = custom_dish.taken_names(food_system, data_dir)
        retry = ""
        for _attempt in range(2):
            try:
                response = await model_usage.text_chat(
                    provider,
                    data_dir=data_dir,
                    config=getattr(self.plugin, "config", {}) or {},
                    session_id="cook_custom::panel",
                    prompt=custom_dish.prompt(selection, cuisines, retry=retry),
                    system_prompt=custom_dish.SYSTEM_PROMPT,
                )
                dish = custom_dish.parse(str(getattr(response, "completion_text", "") or ""), selection, cuisines, set())
            except model_usage.DailyLimitReached as exc:
                return {"ok": False, "error": str(exc)}
            except ValueError as exc:
                retry = str(exc)
                continue
            except Exception as exc:
                logger.warning("[模拟人生] 自制菜品生成失败：%s", exc)
                return {"ok": False, "error": "调用模型失败，稍后再试"}
            dish = custom_dish.save(
                data_dir, dish, created_at=datetime.now(self.plugin.timezone).isoformat(timespec="seconds"),
                unique=True, reserved_names=taken,
            )
            logger.info("[模拟人生] 自制菜品：%s（%s）", dish["name"], dish["method"])
            return {"ok": True, "dish": dish}
        return {"ok": False, "error": f"AI 这次没想出来（{retry or '没有给出可用的结果'}），再点一次"}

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
            result = {
                "ok": True,
                "text": text,
                "persona_id": persona_builder.persona_id_for(requirements.get("name") or ""),
                "removed": removed,
                "missed": missed,
            }
            if len(requirements["existing"]) > persona_builder.EXISTING_LIMIT:
                result["note"] = (
                    f"原文超过 {persona_builder.EXISTING_LIMIT} 字，模型只检查了前 "
                    f"{persona_builder.EXISTING_LIMIT} 字；后面的部分原样保留，请自己看一眼有没有要删的句子"
                )
            return result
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
            # 保留原文模式要整段原文；只有前 EXISTING_LIMIT 字会给模型看
            "text": text[: persona_builder.EXISTING_KEEP_LIMIT],
            "truncated": len(text) > persona_builder.EXISTING_LIMIT,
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
    def _storage_repo_locks(self) -> list[asyncio.Lock]:
        storage = getattr(self.plugin, "storage", None)
        locks: list[asyncio.Lock] = []
        for name in ("plans_repo", "sessions_repo"):
            lock = getattr(getattr(storage, name, None), "lock", None)
            if isinstance(lock, asyncio.Lock):
                locks.append(lock)
        return locks

    async def _restore_holding_storage(self, endpoint: str, method: str, params: dict, payload: dict) -> dict:
        """恢复备份时按住 plans/sessions 的写锁，直到内存重新载入完毕。

        否则恢复写盘后、重新载入前，聊天里的 save_plans/save_sessions 会把旧的
        内存数据写回去，随后的载入又把旧数据读回来，恢复就白做了。
        """
        held: list[asyncio.Lock] = []
        restored = False
        try:
            for lock in self._storage_repo_locks():
                await lock.acquire()
                held.append(lock)
            result = await asyncio.to_thread(self.dispatch, endpoint, method, params, payload)
            restored = isinstance(result, dict) and bool(result.get("ok"))
            if restored:
                await self._reload_after_restore(storage_locked=bool(held))
        finally:
            for lock in reversed(held):
                lock.release()
        storage = getattr(self.plugin, "storage", None)
        if restored and held and storage is not None:
            # 恢复期间排队的保存带着旧数据，会在放锁后先写；再按恢复后的内存存一遍
            try:
                await storage.save_plans()
                await storage.save_sessions()
            except Exception as exc:
                logger.warning("[模拟人生] 恢复后回写日程/会话失败：%s", exc)
        return result

    async def _reload_after_restore(self, *, storage_locked: bool = False) -> None:
        """Bring restored files up to date and drop the in-memory copies they replaced."""
        plugin = self.plugin
        try:
            data_dir = self.plans_path.parent
            version = str(migrations.load_manifest(data_dir).get("plugin_version") or "")
            await asyncio.to_thread(migrations.migrate_all, data_dir, plugin_version=version)
            storage = getattr(plugin, "storage", None)
            if storage is not None:
                if storage_locked:
                    # 写锁在调用方手里：用一个新实例读盘，再换进现有对象
                    fresh = type(storage)(data_dir)
                    await fresh.load()
                    storage.plans = fresh.plans
                    storage.schedule_requirements = fresh.schedule_requirements
                    storage.sessions = fresh.sessions
                else:
                    await storage.load()
            long_term = getattr(plugin, "long_term", None)
            if long_term is not None:
                await long_term.load()
            # 手动设定的天气也跟着备份回到当时的样子
            await asyncio.to_thread(weather_override.install, data_dir)
        except Exception as exc:
            logger.warning("[模拟人生] 恢复后重新载入数据失败，重启插件后生效：%s", exc)
        self._drop_cached_copies()

    def _drop_cached_copies(self) -> None:
        """旅行和聊天日程检测把文件缓存在内存里，恢复后要丢掉，否则下次保存会写回旧数据。"""
        plugin = self.plugin
        services = {}
        for service in (
            getattr(plugin, "travel", None),
            getattr(getattr(plugin, "plan_generator", None), "travel", None),
        ):
            if service is not None:
                services[id(service)] = service
        for service in services.values():
            try:
                if callable(getattr(service, "reset", None)):
                    service.reset()
                elif hasattr(service, "_trips"):
                    lock = getattr(service, "lock", None)
                    if lock is not None:
                        with lock:
                            service._trips = None
                    else:
                        service._trips = None
            except Exception:
                logger.debug("[模拟人生] 清除旅行缓存失败", exc_info=True)
        state = getattr(plugin, "chat_schedule_state", None)
        if state is not None:
            try:
                if callable(getattr(state, "reset", None)):
                    state.reset()
                elif hasattr(state, "_data"):
                    state._data = None
            except Exception:
                logger.debug("[模拟人生] 清除聊天日程检测缓存失败", exc_info=True)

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
                # 用这次出发的行程；snapshot 的 trip 只是第一辆车的
                trip = result.get("trip") or {}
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
            if endpoint == "home_art":
                return self._get_home_art(ctx)
            if endpoint == "decor/items":
                return self._get_decor_items(ctx)
            if endpoint == "fridge":
                return self._get_fridge(ctx)
            if endpoint == "fridge/recipe":
                return self._get_fridge_recipe(ctx)
            if endpoint == "cooking/dishes":
                return self._get_cooking_dishes(ctx)
            if endpoint == "cooking/pantry":
                return self._get_cooking_pantry(ctx)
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
            if endpoint in {"decor/place", "decor/store", "decor/reset", "decor/look"}:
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
            if endpoint == "cooking/shopping":
                return self._post_cooking_shopping(replace(ctx, actual=actual))
            if endpoint == "cooking/custom_delete":
                return self._post_cooking_custom_delete(ctx)
            if endpoint == "gift/dismiss":
                return self._post_gift_dismiss(replace(ctx, action=action, actual=actual))
            if endpoint == "gift/accept":
                return self._post_gift_accept(replace(ctx, action=action, actual=actual, current=current))
            if endpoint == "cooking/serve":
                return self._post_cooking_serve(replace(ctx, actual=actual))
        return {"ok": False, "error": "未知视图操作"}
