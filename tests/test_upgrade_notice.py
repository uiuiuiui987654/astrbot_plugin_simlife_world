"""After an upgrade that renames things, subscribed chats and the panel get told once."""

import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from astrbot_plugin_simlife_world.core import upgrade_notice
from astrbot_plugin_simlife_world.core.mixins import admin_commands
from astrbot_plugin_simlife_world.core.mixins.admin_commands import AdminCommandsMixin


class Versions(unittest.TestCase):
    def test_notes_between(self):
        self.assertEqual(upgrade_notice.version_tuple("v2.1.0"), (2, 1, 0))
        self.assertEqual(len(upgrade_notice.notes_between("2.1.0", "3.0.0")), 1)
        self.assertEqual(upgrade_notice.notes_between("3.0.0", "3.1.0"), [])
        self.assertEqual(upgrade_notice.notes_between("2.1.0", "2.9.0"), [])


class State(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def test_fresh_install_sees_nothing(self):
        self.assertEqual(upgrade_notice.prepare(self.dir, "", "3.0.0", had_data=False), [])
        self.assertEqual(upgrade_notice.panel_notes(self.dir), [])

    def test_upgrade_is_announced_once_per_chat_and_until_dismissed(self):
        notes = upgrade_notice.prepare(self.dir, "2.1.0", "3.0.0", had_data=True)
        self.assertIn("/模拟人生", notes[0])
        self.assertEqual(upgrade_notice.unsent_sessions(self.dir, ["a", "b"]), ["a", "b"])
        upgrade_notice.mark_sent(self.dir, "a")
        self.assertEqual(upgrade_notice.unsent_sessions(self.dir, ["a", "b"]), ["b"])
        self.assertEqual(upgrade_notice.prepare(self.dir, "3.0.0", "3.0.0", had_data=True), notes)  # restart: nothing new
        self.assertEqual(upgrade_notice.unsent_sessions(self.dir, ["a", "b"]), ["b"])
        self.assertEqual(upgrade_notice.panel_notes(self.dir), notes)
        upgrade_notice.dismiss(self.dir)
        self.assertEqual(upgrade_notice.panel_notes(self.dir), [])

    def test_data_without_a_recorded_version_counts_as_old(self):
        self.assertEqual(len(upgrade_notice.prepare(self.dir, "", "3.0.0", had_data=True)), 1)


class Delivery(unittest.IsolatedAsyncioTestCase):
    async def test_sent_to_each_subscribed_private_chat(self):
        with tempfile.TemporaryDirectory() as tmp:
            host = AdminCommandsMixin()
            host.data_dir = Path(tmp)
            host.policy = SimpleNamespace(enabled_sessions=lambda: ["qq:FriendMessage:1", "qq:GroupMessage:2", "qq:FriendMessage:3"])
            host.context = SimpleNamespace(send_message=AsyncMock(return_value=True))
            with patch.object(admin_commands, "UPGRADE_NOTICE_DELAY_SECONDS", 0), patch(
                "astrbot_plugin_simlife_world.core.mixins.common._plugin_version", return_value="3.0.0"
            ):
                task = host._start_upgrade_notice("2.1.0", True)
                await task
            sent_to = [call.args[0] for call in host.context.send_message.await_args_list]
            self.assertEqual(sent_to, ["qq:FriendMessage:1", "qq:FriendMessage:3"])  # not the group
            self.assertIsNone(host._start_upgrade_notice("3.0.0", True))  # everyone has it now


if __name__ == "__main__":
    unittest.main()
