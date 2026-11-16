"""Release archives contain full source/assets, never the developer's runtime data."""

import importlib.util
import tempfile
import unittest
import zipfile
from pathlib import Path

SPEC = importlib.util.spec_from_file_location("build_release", Path(__file__).resolve().parents[1] / "tools/build_release.py")
release = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(release)


class ReleasePackage(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.source = self.root / "source"
        for relative in release.REQUIRED:
            self.write(relative, "placeholder")
        self.write("metadata.yaml", "name: astrbot_plugin_simlife_world\nversion: v3.0.0\n")

    def write(self, relative, text):
        path = self.source / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")

    def test_complete_reproducible_package_excludes_local_state(self):
        included = ("core/new_feature.py", "core/goods_catalog.json", "tests/data/upgrade.json",
                    "views/life/src/app/00-core.js", ".astrbot-plugin/i18n/zh-CN.json", ".github/workflows/ci.yml")
        excluded = ("data/cmd_config.json", "data/temp/photo.png", ".git/config", ".claude/settings.json",
                    ".env", "core/__pycache__/cached.pyc", "core/.env", "core/debug.log",
                    "views/life/app.js.bak-old", "tools/local.zip", "dev/note.txt", "backups/owner.json")
        for relative in (*included, *excluded):
            self.write(relative, relative)
        first = release.build(self.source, self.root / "first.zip")
        second = release.build(self.source, self.root / "second.zip")
        self.assertEqual(first["sha256"], second["sha256"])
        with zipfile.ZipFile(self.root / "first.zip") as archive:
            self.assertIsNone(archive.testzip())
            names = set(archive.namelist())
            for relative in included:
                self.assertIn(f"astrbot_plugin_simlife_world/{relative}", names)
            for relative in excluded:
                self.assertNotIn(f"astrbot_plugin_simlife_world/{relative}", names)
        self.assertTrue((self.root / "first.manifest.json").is_file())
        self.assertIn(first["sha256"], (self.root / "first.zip.sha256").read_text())

    def test_missing_runtime_asset_preserves_existing_archive(self):
        (self.source / "views/life/app.js").unlink()
        output = self.root / "existing.zip"
        output.write_bytes(b"existing release")
        with self.assertRaisesRegex(ValueError, "missing release files"):
            release.build(self.source, output)
        self.assertEqual(output.read_bytes(), b"existing release")

    def test_artifacts_cannot_be_written_into_packaged_sources(self):
        with self.assertRaisesRegex(ValueError, "outside packaged source"):
            release.build(self.source, self.source / "core/release.zip")

    def test_metadata_cannot_escape_archive_root(self):
        self.write("metadata.yaml", "name: ../../elsewhere\nversion: v3.0.0\n")
        with self.assertRaisesRegex(ValueError, "valid name and version"):
            release.build(self.source, self.root / "bad.zip")
