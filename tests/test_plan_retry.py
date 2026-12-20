"""A day whose schedule could not be generated is tried again later, not left empty."""

import asyncio
import unittest
from datetime import date, datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

from astrbot_plugin_simlife_world.core.mixins import planning
from astrbot_plugin_simlife_world.core.models import DailyPlan
from astrbot_plugin_simlife_world.main import SimLifeWorldPlugin

TZ = timezone(timedelta(hours=8))
DAY = date(2026, 11, 11)
PERSONA = SimpleNamespace(id="alice", prompt="persona")
FAILED = DailyPlan(date=DAY.isoformat(), persona_id="alice", theme="生成失败", mood="未知", outfit=None, timeline=(), status="failed")
GOOD = DailyPlan(date=DAY.isoformat(), persona_id="alice", theme="居家日", mood="平静", outfit=None, timeline=())


def host(now: datetime, stored: DailyPlan | None = FAILED):
    plugin = object.__new__(SimLifeWorldPlugin)
    plugin.config = {}
    plugin.data_dir = None
    plugin.refresh_lock = asyncio.Lock()
    plugin._now = lambda: now
    plugin.runtime = SimpleNamespace(add_date_job=Mock())
    plugin.storage = SimpleNamespace(get_plan=Mock(return_value=stored), save_sessions=AsyncMock())
    plugin.policy = SimpleNamespace(enabled_sessions=Mock(return_value=["friend-1", "group-1"]))
    plugin.personas = SimpleNamespace(resolve=AsyncMock(return_value=PERSONA))
    plugin._ensure_plan = AsyncMock(return_value=GOOD)
    plugin._fit_world_event = Mock()
    plugin._schedule_session = AsyncMock()
    return plugin


class PlanRetry(unittest.IsolatedAsyncioTestCase):
    def test_a_failed_day_is_queued_again(self):
        plugin = host(datetime(2026, 11, 11, 0, 1, tzinfo=TZ))
        plugin._queue_plan_retry("alice", DAY, 1)
        job_id, run_at, callback, *args = plugin.runtime.add_date_job.call_args.args
        self.assertEqual(job_id, planning.PLAN_RETRY_JOB + "alice")
        self.assertEqual(run_at, datetime(2026, 11, 11, 0, 21, tzinfo=TZ))
        self.assertEqual(args, ["alice", DAY.isoformat(), 1])

    def test_it_gives_up_after_the_last_wait_and_never_runs_into_tomorrow(self):
        plugin = host(datetime(2026, 11, 11, 9, 0, tzinfo=TZ))
        plugin._queue_plan_retry("alice", DAY, len(planning.PLAN_RETRY_MINUTES) + 1)
        plugin.runtime.add_date_job.assert_not_called()
        late = host(datetime(2026, 11, 11, 23, 50, tzinfo=TZ))
        late._queue_plan_retry("alice", DAY, 1)
        late.runtime.add_date_job.assert_not_called()

    async def test_the_retry_plans_the_day_and_schedules_every_chat(self):
        plugin = host(datetime(2026, 11, 11, 0, 21, tzinfo=TZ))
        await plugin._retry_failed_plan("alice", DAY.isoformat(), 1)
        plugin._ensure_plan.assert_awaited_once_with(PERSONA, DAY, force=True)
        self.assertEqual([call.args[0] for call in plugin._schedule_session.await_args_list], ["friend-1", "group-1"])
        plugin.runtime.add_date_job.assert_not_called()

    async def test_still_failing_waits_longer(self):
        plugin = host(datetime(2026, 11, 11, 0, 21, tzinfo=TZ))
        plugin._ensure_plan = AsyncMock(return_value=FAILED)
        await plugin._retry_failed_plan("alice", DAY.isoformat(), 1)
        plugin._schedule_session.assert_not_awaited()
        _job, run_at, _callback, *args = plugin.runtime.add_date_job.call_args.args
        self.assertEqual(run_at, datetime(2026, 11, 11, 1, 1, tzinfo=TZ))
        self.assertEqual(args[-1], 2)

    async def test_nothing_to_do_when_the_day_exists_or_is_over(self):
        planned = host(datetime(2026, 11, 11, 0, 21, tzinfo=TZ), stored=GOOD)
        await planned._retry_failed_plan("alice", DAY.isoformat(), 1)
        planned._ensure_plan.assert_not_awaited()
        next_day = host(datetime(2026, 11, 12, 0, 5, tzinfo=TZ))
        await next_day._retry_failed_plan("alice", DAY.isoformat(), 1)
        next_day._ensure_plan.assert_not_awaited()


if __name__ == "__main__":
    unittest.main()
