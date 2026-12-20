"""Bodies of the /模拟人生 sub-commands (wallet, savings, items, books, self-check …).

The decorated handlers stay in ``main.py`` (AstrBot reads their signatures and
docstrings); they forward here.
"""

from __future__ import annotations

import asyncio
import base64
import re
from datetime import date, timedelta

from astrbot.api import logger
from astrbot.api.event import AstrMessageEvent, MessageChain
from astrbot.api.message_components import Image

from .. import her_name
from .. import migrations
from .. import owner_rhythm, setting_checks
from .. import platforms
from .. import privacy
from .. import (
    affection,
    books,
    delivery,
    goods,
    money,
    view_state,
    weekly,
)
from ..proactive import session_kind
from .common import (
    _plugin_version,
    _frontend_ui_version,
)




class UserCommandsMixin:
    async def _do_accept_pending_gift(self, event: AstrMessageEvent):
        umo = event.unified_msg_origin
        try:
            persona = await self.personas.resolve(umo)
            pending = await asyncio.to_thread(
                view_state.load_pending_actions,
                self.data_dir / "plans.json", persona.id
            )
        except view_state.PendingActionDataError as exc:
            yield event.plain_result(str(exc))
            return
        except Exception as exc:
            logger.warning("[模拟人生] 读取待处理递东西失败: %s", exc)
            yield event.plain_result("读取待处理动作失败，请稍后重试。")
            return
        gift = next((action for action in pending if (action.get("kind") or "gift") == "gift"), None)
        if gift is None:
            if pending:
                yield event.plain_result("没有待递的礼物。给钱和实现愿望请在观察窗确认。")
                return
            yield event.plain_result("现在没有待处理的递东西动作。")
            return
        if not (self._interaction_settings().get("enable", True)):
            yield event.plain_result("即时互动已关闭，无法递东西。")
            return
        try:
            result = await asyncio.to_thread(
                self.view_api.dispatch, "gift/accept", "POST",
                {"persona": persona.id}, {"id": gift["id"]},
            )
        except view_state.PendingActionDataError as exc:
            yield event.plain_result(str(exc))
            return
        except Exception as exc:
            logger.warning("[模拟人生] 命令递东西失败: %s", exc)
            yield event.plain_result("递东西失败，请稍后重试。")
            return
        if not result["ok"]:
            yield event.plain_result(result.get("error") or "递东西失败，请稍后重试。")
            return
        label = result["label"]
        logger.info(
            "[模拟人生] 通过命令接受递东西 umo=%s action=%s",
            umo,
            label,
        )
        yield event.plain_result(
            f"已{label}，{her_name.get()}正在回应；观察窗里也能看到互动结果。"
        )

    async def _do_clear_pending_gift(self, event: AstrMessageEvent):
        try:
            persona = await self.personas.resolve(event.unified_msg_origin)
            count = view_state.clear_pending_actions(
                self.data_dir / "plans.json", persona.id
            )
        except Exception as exc:
            logger.warning("[模拟人生] 清空待处理动作失败: %s", exc)
            yield event.plain_result("清空待处理动作失败，请稍后重试。")
            return
        yield event.plain_result(
            f"已清空 {count} 个待处理动作。" if count else "当前没有待处理动作。"
        )

    async def _do_show_wallet(self, event: AstrMessageEvent):
        try:
            persona = await self.personas.resolve(event.unified_msg_origin)
            await self._process_deliveries(persona, self._now())
            await self._settle_work_income(
                persona, self._now().date() - timedelta(days=1)
            )
            await self._settle_work_income(
                persona, self._now().date(), before=self._now()
            )
            text = self._wallet_text(persona.id)
        except Exception as exc:
            logger.warning("[模拟人生] 钱包查询失败: %s", exc)
            yield event.plain_result("钱包暂时无法读取，请稍后重试。")
            return
        yield event.plain_result(text)

    async def _do_show_deliveries(self, event: AstrMessageEvent):
        try:
            persona = await self.personas.resolve(event.unified_msg_origin)
            await self._process_deliveries(persona, self._now())
            orders = delivery.list_orders(self.data_dir, persona.id)
        except Exception as exc:
            logger.warning("[模拟人生] 快递查询失败: %s", exc)
            yield event.plain_result("快递信息暂时无法读取。")
            return
        if not orders:
            yield event.plain_result("现在没有在路上的快递。")
            return
        lines = ["正在配送："]
        for order in orders:
            goods = order.get("goods") or {}
            lines.append(
                f"{goods.get('name') or '商品'} ×{order.get('quantity') or 1} · "
                f"预计 {str(order.get('deliver_at') or '')[11:16]} 送到"
            )
        yield event.plain_result("\n".join(lines))

    async def _do_show_money_ledger(self, event: AstrMessageEvent):
        try:
            persona = await self.personas.resolve(event.unified_msg_origin)
            now = self._now()
            await self._settle_work_income(
                persona, now.date() - timedelta(days=1)
            )
            await self._settle_work_income(
                persona, now.date(), before=now
            )
            snapshot = money.snapshot(
                self.data_dir, persona.id, limit=10
            )
        except Exception as exc:
            logger.warning("[模拟人生] 流水查询失败: %s", exc)
            yield event.plain_result("流水暂时无法读取，请稍后重试。")
            return
        currency = str(self._money_settings().get("currency") or "元")
        lines = [
            f"钱包余额：{money.format_money(snapshot['balance'])} {currency}",
            "最近流水：",
        ]
        transactions = snapshot.get("transactions") or []
        if not transactions:
            lines.append("还没有收支记录。")
        for item in transactions:
            amount = float(item.get("amount") or 0)
            sign = "+" if amount >= 0 else ""
            lines.append(
                f"{str(item.get('at') or '')[5:16]}  "
                f"{sign}{money.format_money(amount)} {currency}  "
                f"{item.get('reason') or ''}"
            )
        yield event.plain_result("\n".join(lines))

    async def _do_set_savings_goal_command(self, event: AstrMessageEvent):
        raw = str(event.get_message_str() or "")
        match = re.search(
            r"存款目标\s*(\S+)\s*([0-9]+(?:\.[0-9]+)?)\s*(.*)", raw
        )
        if not match:
            yield event.plain_result(
                "用法：/模拟人生 存款目标 相机 500 想拍照"
            )
            return
        goal_name = match.group(1)
        target = float(match.group(2))
        wish = match.group(3).strip()
        if target <= 0 or target > 100000:
            yield event.plain_result("目标金额需要在 0 到 100000 元之间。")
            return
        try:
            persona = await self.personas.resolve(event.unified_msg_origin)
            result = await asyncio.to_thread(
                money.set_goal,
                self.data_dir,
                persona.id,
                goal_name,
                target,
                wish=wish,
                at=self._now(),
            )
        except Exception as exc:
            logger.warning("[模拟人生] 设置存款目标失败: %s", exc)
            yield event.plain_result("存款目标设置失败，请稍后重试。")
            return
        if not result.get("ok"):
            yield event.plain_result(result.get("error") or "设置失败。")
            return
        goal = result.get("goal") or {}
        currency = str(self._money_settings().get("currency") or "元")
        detail = (
            f"攒够后想让你实现：{wish}。"
            if wish
            else "攒够后她会来向你提愿望。"
        )
        yield event.plain_result(
            f"已设置存款目标：{goal.get('name')} "
            f"{money.format_money(goal.get('target') or 0)} {currency}。"
            + detail
        )

    async def _do_show_savings_goal(self, event: AstrMessageEvent):
        try:
            persona = await self.personas.resolve(event.unified_msg_origin)
            snapshot = money.snapshot(
                self.data_dir, persona.id, limit=1
            )
        except Exception as exc:
            logger.warning("[模拟人生] 存款目标查询失败: %s", exc)
            yield event.plain_result("存款目标暂时无法读取。")
            return
        goal = snapshot.get("goal")
        if not goal:
            yield event.plain_result(
                "还没有存款目标。可以发送：/模拟人生 存款目标 相机 500"
            )
            return
        currency = str(self._money_settings().get("currency") or "元")
        wish = str(goal.get("wish") or "").strip()
        wish_line = f"\n愿望：{wish}" if wish else ""
        if goal.get("fulfilled"):
            yield event.plain_result(
                f"存款目标「{goal['name']}」已经实现过了。"
                f"当前余额 {money.format_money(goal['progress'])} {currency}。"
                + wish_line
            )
            return
        if goal.get("achieved"):
            yield event.plain_result(
                f"存款目标「{goal['name']}」已经达成！"
                f"当前 {money.format_money(goal['progress'])} {currency}。"
                + wish_line
                + "\n观察窗里应该已经有愿望按钮，点一下就能实现。"
            )
            return
        yield event.plain_result(
            f"存款目标：{goal['name']} "
            f"{money.format_money(goal['target'])} {currency}\n"
            f"当前进度：{money.format_money(goal['progress'])} {currency}，"
            f"还差 {money.format_money(goal['remaining'])} {currency}。"
            + wish_line
        )

    async def _do_show_goods(self, event: AstrMessageEvent):
        raw = str(event.get_message_str() or "")
        category = re.sub(r"^.*?商品\s*", "", raw, count=1).strip()
        items = goods.list_goods(category, limit=80)
        if not items:
            yield event.plain_result("这个分类下暂时没有商品。")
            return
        lines = ["商店商品："]
        for item in items:
            lines.append(
                f"{item.get('icon') or '·'} {item.get('name')} "
                f"{item.get('price')} 元 · {item.get('category')}"
            )
        yield event.plain_result("\n".join(lines))

    async def _do_show_possessions(self, event: AstrMessageEvent):
        try:
            persona = await self.personas.resolve(event.unified_msg_origin)
            snapshot = money.snapshot(
                self.data_dir, persona.id, limit=1, possession_limit=None
            )
        except Exception as exc:
            logger.warning("[模拟人生] 物品查询失败: %s", exc)
            yield event.plain_result("物品暂时无法读取。")
            return
        items = snapshot.get("possessions") or []
        if not items:
            yield event.plain_result("她还没有买过或实现过什么东西。")
            return
        currency = str(self._money_settings().get("currency") or "元")
        lines = [f"已经拥有 {len(items)} 件物品："]
        if len(items) > 10:
            lines.append("以下为最近十件，完整清单请打开面板背包。")
        for item in items[-10:]:
            price = float(item.get("price") or 0)
            lines.append(
                f"{item.get('name')} · {price:g} {currency} · "
                f"{item.get('source') or ''}"
            )
        yield event.plain_result("\n".join(lines))

    async def _do_use_item_command(self, event: AstrMessageEvent):
        raw = str(event.get_message_str() or "")
        query = re.sub(r"^.*?使用\s*", "", raw, count=1).strip()
        if not query:
            yield event.plain_result("用法：/模拟人生 使用 奶茶")
            return
        try:
            persona = await self.personas.resolve(event.unified_msg_origin)
            result = await asyncio.to_thread(
                goods.use_item,
                self.data_dir,
                persona.id,
                query,
                at=self._now(),
            )
        except Exception as exc:
            logger.warning("[模拟人生] 使用物品失败: %s", exc)
            yield event.plain_result("这件东西暂时用不了。")
            return
        if not result.get("ok"):
            yield event.plain_result(result.get("error") or "没有这件东西。")
            return
        item = result.get("item") or {}
        effects = result.get("effects") or {}
        effect_text = "、".join(
            f"{key} {value:+g}" for key, value in effects.items()
        )
        yield event.plain_result(
            f"{her_name.get()}用了{item.get('name') or '物品'}。"
            + (f"效果：{effect_text}。" if effect_text else "")
        )

    async def _do_place_item_command(self, event: AstrMessageEvent):
        raw = str(event.get_message_str() or "")
        match = re.search(r"摆放\s*(\S+)\s+(\S+)", raw)
        if not match:
            yield event.plain_result("用法：/模拟人生 摆放 相机 书房")
            return
        item_name, room_name = match.group(1), match.group(2)
        try:
            persona = await self.personas.resolve(event.unified_msg_origin)
            result = await asyncio.to_thread(
                money.place_possession,
                self.data_dir,
                persona.id,
                item_name,
                room_name,
            )
        except Exception as exc:
            logger.warning("[模拟人生] 摆放物品失败: %s", exc)
            yield event.plain_result("这件东西暂时摆不出去。")
            return
        if not result.get("ok"):
            yield event.plain_result(result.get("error") or "没有这件东西。")
            return
        yield event.plain_result(
            f"把{result['item'].get('name') or '物品'}摆到了{room_name}。"
        )

    async def _do_set_nickname(self, event: AstrMessageEvent):
        raw = str(event.get_message_str() or "")
        nickname = re.sub(r"^.*?称呼\s*", "", raw, count=1).strip()
        try:
            persona = await self.personas.resolve(event.unified_msg_origin)
        except Exception as exc:
            logger.warning("[模拟人生] 称呼解析失败: %s", exc)
            yield event.plain_result("称呼暂时无法设置。")
            return
        if not nickname:
            info = affection.snapshot(
                self.data_dir, persona.id, now=self._now()
            )
            yield event.plain_result(
                f"{her_name.get()}现在称呼你为：{info.get('nickname') or '主人'}。"
                "修改用法：/模拟人生 称呼 老板"
            )
            return
        result = affection.set_nickname(
            self.data_dir,
            persona.id,
            nickname,
            now=self._now(),
        )
        if not result.get("ok"):
            yield event.plain_result(result.get("error") or "称呼设置失败。")
            return
        yield event.plain_result(
            f"{her_name.get()}现在会称呼你为「{result.get('nickname')}」。"
        )

    async def _do_show_weekly_report(self, event: AstrMessageEvent):
        try:
            persona = await self.personas.resolve(event.unified_msg_origin)
            report = weekly.build(
                self.data_dir, persona.id, now=self._now()
            )
        except Exception as exc:
            logger.warning("[模拟人生] 周报生成失败: %s", exc)
            yield event.plain_result("周报暂时无法生成。")
            return
        yield event.plain_result(weekly.format_report(report))

    async def _do_show_yearly_report(self, event: AstrMessageEvent):
        try:
            persona = await self.personas.resolve(event.unified_msg_origin)
            report = weekly.build(
                self.data_dir, persona.id, now=self._now(), days=365
            )
        except Exception as exc:
            logger.warning("[模拟人生] 年度总结生成失败: %s", exc)
            yield event.plain_result("年度总结暂时无法生成。")
            return
        yield event.plain_result(weekly.format_report(report))

    async def _do_show_monthly_report(self, event: AstrMessageEvent):
        try:
            persona = await self.personas.resolve(event.unified_msg_origin)
            report = weekly.build(
                self.data_dir, persona.id, now=self._now(), days=30
            )
        except Exception as exc:
            logger.warning("[模拟人生] 月报生成失败: %s", exc)
            yield event.plain_result("月报暂时无法生成。")
            return
        yield event.plain_result(weekly.format_report(report))

    async def _do_read_book_command(self, event: AstrMessageEvent):
        raw = str(event.get_message_str() or "")
        query = re.sub(r"^.*?读书\s*", "", raw, count=1).strip()
        if not query:
            titles = "、".join(
                str(book.get("title") or "")
                for book in books.list_books()
            )
            yield event.plain_result(f"想读哪本？书架上有：{titles}")
            return
        book = books.find_book(query)
        if book is None:
            yield event.plain_result("没找到这本书。")
            return
        yield event.plain_result(books.render_book(book, 1))

    async def _do_show_bookshelf(self, event: AstrMessageEvent):
        try:
            persona = await self.personas.resolve(event.unified_msg_origin)
            snapshot = money.snapshot(
                self.data_dir, persona.id, limit=1, possession_limit=None
            )
        except Exception as exc:
            logger.warning("[模拟人生] 书架查询失败: %s", exc)
            yield event.plain_result("书架暂时无法读取。")
            return
        lines = ["书架："]
        owned_books = []
        catalog = books.load_books()
        for item in snapshot.get("possessions") or []:
            book_id = str(item.get("book_id") or "").strip()
            book = books.find_book(book_id or str(item.get("name") or ""), catalog=catalog)
            if book is None:
                continue
            owned_books.append(book)
            total = len(book.get("chapters") or [])
            progress = books.get_progress(
                self.data_dir, persona.id, str(book.get("id") or "")
            )
            state_text = (
                "已读完"
                if progress.get("finished")
                else f"读到第 {progress.get('chapter')} / {total} 章"
            )
            notes = progress.get("notes") or []
            lines.append(
                f"《{book.get('title')}》{state_text}"
                + (f" · {len(notes)} 条笔记" if notes else "")
            )
        if not owned_books:
            yield event.plain_result("她还没有买书。")
            return
        yield event.plain_result("\n".join(lines))

    async def _do_show_reading_notes(self, event: AstrMessageEvent):
        try:
            persona = await self.personas.resolve(event.unified_msg_origin)
            snapshot = money.snapshot(
                self.data_dir, persona.id, limit=1, possession_limit=None
            )
        except Exception as exc:
            logger.warning("[模拟人生] 读书笔记查询失败: %s", exc)
            yield event.plain_result("读书笔记暂时无法读取。")
            return
        lines = ["读书笔记："]
        catalog = books.load_books()
        for item in snapshot.get("possessions") or []:
            book_id = str(item.get("book_id") or "").strip()
            book = books.find_book(book_id or str(item.get("name") or ""), catalog=catalog)
            if book is None:
                continue
            progress = books.get_progress(
                self.data_dir, persona.id, str(book.get("id") or "")
            )
            for note in progress.get("notes") or []:
                lines.append(
                    f"《{book.get('title')}》：{note.get('text')}"
                )
        if len(lines) == 1:
            yield event.plain_result("她还没有写读书笔记。")
            return
        yield event.plain_result("\n".join(lines[-12:]))

    async def _do_give_money(self, event: AstrMessageEvent):
        raw = str(event.get_message_str() or "")
        match = re.search(r"(?:给钱|转账)\s*([0-9]+(?:\.[0-9]+)?)", raw)
        amount = float(match.group(1)) if match else 0.0
        if amount <= 0:
            yield event.plain_result("用法：/模拟人生 给钱 100")
            return
        if amount > 100000:
            yield event.plain_result("一次最多给 100000 元。")
            return
        try:
            persona = await self.personas.resolve(event.unified_msg_origin)
            result = await asyncio.to_thread(
                money.add,
                self.data_dir,
                persona.id,
                amount,
                "主人给的钱",
                kind="master",
                at=self._now(),
            )
        except Exception as exc:
            logger.warning("[模拟人生] 给钱失败: %s", exc)
            yield event.plain_result("转账失败，请稍后重试。")
            return
        await self._maybe_queue_goal_wish(persona)
        currency = str(self._money_settings().get("currency") or "元")
        yield event.plain_result(
            f"已给{her_name.get()} {money.format_money(amount)} {currency}，"
            f"当前余额 {money.format_money(result['balance'])} {currency}。"
        )

    async def _do_create_test_pending_gift(self, event: AstrMessageEvent):
        try:
            persona = await self.personas.resolve(event.unified_msg_origin)
            action = view_state.queue_pending_action(
                self.data_dir / "plans.json",
                persona=persona.id,
                label=f"把东西递给{her_name.get()}",
                source="[测试按钮] 管理员创建",
                now=self._now(),
            )
        except Exception as exc:
            logger.warning("[模拟人生] 创建测试按钮失败: %s", exc)
            yield event.plain_result("创建测试按钮失败，请稍后重试。")
            return
        yield event.plain_result(
            f"已创建测试按钮：{action.get('label')}。"
            "请完全关闭观察窗再打开并 Ctrl+Shift+R；"
            "如果仍然看不到，发送 /模拟人生 递东西 即可。"
        )

    async def _do_platform_test(self, event: AstrMessageEvent):
        umo = event.unified_msg_origin
        try:
            platform = str(event.get_platform_name() or "")
        except Exception:
            logger.debug("[模拟人生] platform_test 出错，已忽略", exc_info=True)
            platform = ""
        platform = platform or umo.split(":", 1)[0] or "unknown"
        results: dict[str, str] = {}

        async def attempt(key: str, chain: MessageChain) -> None:
            try:
                sent = await self.context.send_message(umo, chain)
                results[key] = "ok" if sent else "fail: 平台返回发送失败"
            except Exception as exc:
                logger.warning("[模拟人生] 平台测试 %s 失败: %s", key, exc)
                results[key] = f"fail: {type(exc).__name__}"

        png = platforms.tiny_png()
        path = platforms.spool_image(self.data_dir, png)
        await attempt("text", MessageChain().message("【平台测试 1/4】主动发文字"))
        await attempt("image_file", MessageChain(chain=[Image.fromFileSystem(str(path))]))
        await attempt(
            "image_base64",
            MessageChain(chain=[Image.fromBase64(base64.b64encode(png).decode("ascii"))]),
        )
        results["reply_image"] = "sent"
        platforms.record_check(self.data_dir, platform, results, now=self._now())
        labels = "\n".join(
            f"{label}：{results.get(key, '未测')}"
            for key, label in platforms.CHECK_LABELS.items()
        )
        yield event.plain_result(
            f"平台：{platforms.platform_label(platform)}\n{labels}\n"
            "第 2、3 张应是淡紫色小方块；下面再发一张作为指令回复（4/4）。"
            "没收到的那一项就是这个平台不支持的方式。"
        )
        yield event.image_result(str(path))

    async def _do_self_check(self, event: AstrMessageEvent):
        umo = event.unified_msg_origin
        kind = session_kind(umo)
        kind_text = "群聊" if kind == "group" else "私聊"
        schedule_allowed = self._schedule_available_for_umo(umo)
        settings_key = "group_settings" if kind == "group" else "friend_settings"
        settings = self.config.get(settings_key, {}) or {}
        sessions = [str(item) for item in (settings.get("session_list") or [])]
        lines = [
            f"插件版本：{_plugin_version()}",
            f"预期前端版本：{_frontend_ui_version()}",
            f"Personal Network：{self._personal_network_status()}",
            f"当前会话：{kind_text}",
            f"日程数据：{'允许使用' if schedule_allowed else '仅私聊，本会话不注入日程'}",
            f"日程私聊限制：{'开启' if self._schedule_private_only() else '关闭'}",
            f"{kind_text}主动开关：{'开启' if settings.get('enable') else '关闭'}",
            f"本会话已订阅：{'是' if umo in sessions else '否'}",
        ]
        if kind == "group":
            lines.extend(
                [
                    f"群聊每日预算：{settings.get('daily_budget_min', 0)}–{settings.get('daily_budget_max', 0)}",
                    f"群聊硬上限：{settings.get('daily_hard_max', 0)}",
                    "群聊隔离：已开启（日程工具移除、旧日程历史清洗、回复过滤）",
                    "群聊窗口消息：不占自主预算、不受普通主动冷却限制",
                ]
            )
        try:
            persona = await self.personas.resolve(umo)
            currency = str(self._money_settings().get("currency") or "元")
            try:
                now = self._now()
                await self._settle_work_income(
                    persona, now.date() - timedelta(days=1)
                )
                await self._settle_work_income(
                    persona, now.date(), before=now
                )
                data_dir = getattr(self, "data_dir", None)
                wallet_balance = (
                    money.balance(data_dir, persona.id)
                    if data_dir is not None
                    else 0.0
                )
            except Exception:
                logger.debug("[模拟人生] self_check 出错，已忽略", exc_info=True)
                wallet_balance = 0.0
            lines.append(
                f"钱包余额：{money.format_money(wallet_balance)} {currency}"
            )
            plan = self.storage.get_plan(self._now().date().isoformat(), persona.id)
            if plan is None:
                lines.append("今日计划：未生成")
            else:
                needs = self._life_needs(plan, self._now(), update_journal=False)
                labels = needs.get("labels") or {}
                label_text = "；".join(
                    f"{title} {labels[key]}"
                    for key, title in (
                        ("energy", "精力"),
                        ("mood", "心情"),
                        ("health", "健康"),
                    )
                    if labels.get(key)
                )
                if label_text:
                    lines.append(f"当前生理：{label_text}")
                states = []
                if needs.get("morning_grogginess") and not needs.get(
                    "morning_grogginess_relief"
                ):
                    states.append("早上没睡醒")
                if needs.get("afternoon_dip") and not needs.get(
                    "afternoon_dip_relief"
                ):
                    states.append("午后犯困")
                if needs.get("evening_sleepiness"):
                    states.append("晚上困了")
                if needs.get("sick"):
                    states.append("生病中")
                elif needs.get("recovering"):
                    states.append("病后恢复中")
                if states:
                    lines.append("当前状态：" + "、".join(states))
            try:
                pending = view_state.load_pending_actions(
                    self.data_dir / "plans.json", persona.id
                )
                if pending:
                    labels = "、".join(
                        str(action.get("label") or "递东西")
                        for action in pending[:3]
                    )
                    lines.append(f"待处理动作：{len(pending)} 个（{labels}）")
                    if any((action.get("kind") or "gift") == "gift" for action in pending):
                        lines.append("可发送 /模拟人生 递东西 接受待递礼物")
                    lines.append("可发送 /模拟人生 清空待处理 取消全部待处理动作")
            except view_state.PendingActionDataError as exc:
                lines.append(str(exc))
            except Exception:
                logger.debug("[模拟人生] self_check 出错，已忽略", exc_info=True)
        except Exception as exc:
            logger.warning("[模拟人生] 自检读取当前状态失败 umo=%s: %s", umo, exc)
        if kind != "group":
            rhythm = owner_rhythm.describe(self.data_dir, umo, self._now())
            lines.append(f"主人作息：{rhythm or '还在学（需要至少 5 天的私聊）'}")
        try:
            findings = setting_checks.check(self.config, getattr(self, "data_dir", None), self.context, self._now())
        except Exception as exc:
            logger.warning("[模拟人生] 设置检查失败：%s", exc)
            findings = []
        lines.append("设置检查：" + ("没有发现问题" if not findings else ""))
        lines.extend(f"{'⚠️' if item['level'] == 'warn' else 'ℹ️'} {item['text']}" for item in findings)
        try:
            state = self.storage.sessions.get(umo)
            if state and str(getattr(state, "date", "")) == self._now().date().isoformat():
                lines.append(
                    f"今日主动：{getattr(state, 'sent_count', 0)}/{getattr(state, 'daily_budget', 0)}"
                )
                lines.append(
                    f"连续未回复：{getattr(state, 'unanswered_count', 0)}"
                )
        except Exception as exc:
            logger.warning("[模拟人生] 自检读取主动状态失败 umo=%s: %s", umo, exc)
        lines.append(migrations.summary(migrations.load_manifest(self.data_dir)))
        camera_config = (self.config.get("camera_settings", {}) or {}) if hasattr(self.config, "get") else {}
        lines.append(
            "绘图密钥来源："
            + privacy.describe_secret_source(
                camera_config.get("api_key"), fallback_env="SIMLIFE_IMAGE_API_KEY"
            )
        )
        lines.append("平台测试：\n" + platforms.format_checks(platforms.load_checks(self.data_dir)))
        yield event.plain_result("\n".join(lines))

    async def _do_show_food_menu(self, event: AstrMessageEvent):
        if not self._schedule_available_for_umo(event.unified_msg_origin):
            yield event.plain_result("日程功能只在私聊里用，群聊中不提供菜单查看。")
            return
        settings = self.config.get("food_settings", {}) or {}
        if not bool(settings.get("enable", True)):
            yield event.plain_result("饮食细节已关闭。")
            return
        persona, plan = await self._ensure_plan_for_umo(event.unified_msg_origin)
        menu = self.plan_generator.food.latest_menu(
            date.fromisoformat(plan.date), persona.id
        )
        prepared = ""
        if session_kind(event.unified_msg_origin) == "friend":
            prepared = await asyncio.to_thread(self.plan_generator.food.prepared_meals_note, persona.id, self._now())
        if not menu and not prepared:
            yield event.plain_result("今天还没有排出菜单；日程生成后会自动安排。")
            return
        yield event.plain_result("\n\n".join(part for part in (self.plan_generator.food.format_menu_text(menu), prepared) if part))
