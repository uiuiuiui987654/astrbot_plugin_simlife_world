"""Release archives contain full source/assets, never the developer's runtime data."""

import importlib.util
import hashlib
import json
import subprocess
import sys
import tempfile
import unittest
import warnings
import zipfile
from pathlib import Path
from unittest.mock import patch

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

    def test_runtime_keeps_assets_docs_and_localization_without_development_files(self):
        retained = ("core/food_catalog.json", "views/life/assets/vendor/three.module.js",
                    "docs/COOKING.md", ".astrbot-plugin/i18n/zh-CN.json")
        omitted = ("tests/test_feature.py", "tools/build_release.py", "pyproject.toml",
                   "views/life/src/app/00-core.js", ".github/workflows/ci.yml")
        for name in (*retained, *omitted):
            self.write(name, "content")
        output = self.root / "install.zip"
        first = release.build(self.source, output, kind="runtime")
        second = release.build(self.source, self.root / "other.zip", kind="runtime")
        self.assertEqual(first["sha256"], second["sha256"])
        self.assertEqual(release.verify(output), first)
        names = {entry["path"] for entry in first["files"]}
        self.assertTrue(set(retained) <= names)
        self.assertFalse(set(omitted) & names)

    def refresh_outer_checksum(self, output, manifest):
        manifest["sha256"] = hashlib.sha256(output.read_bytes()).hexdigest()
        manifest["bytes"] = output.stat().st_size
        output.with_suffix(".manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
        output.with_suffix(".zip.sha256").write_text(f"{manifest['sha256']}  {output.name}\n", encoding="utf-8")

    def test_verification_checks_individual_files_even_when_outer_checksum_matches(self):
        output = self.root / "modified.zip"
        manifest = release.build(self.source, output)
        with zipfile.ZipFile(output) as archive:
            entries = [(entry, archive.read(entry)) for entry in archive.infolist()]
        with zipfile.ZipFile(output, "w") as archive:
            for entry, content in entries:
                archive.writestr(entry, b"changed" if entry.filename.endswith("/main.py") else content)
        self.refresh_outer_checksum(output, manifest)
        with self.assertRaisesRegex(ValueError, "file checksum mismatch"):
            release.verify(output)

    def test_duplicate_archive_entry_is_rejected(self):
        output = self.root / "duplicate.zip"
        manifest = release.build(self.source, output)
        with warnings.catch_warnings():
            warnings.simplefilter("ignore", UserWarning)
            with zipfile.ZipFile(output, "a") as archive:
                archive.writestr("astrbot_plugin_simlife_world/main.py", "duplicate")
        self.refresh_outer_checksum(output, manifest)
        with self.assertRaisesRegex(ValueError, "duplicate archive entry"):
            release.verify(output)

    def test_manifest_cannot_hide_an_unlisted_or_missing_file(self):
        output = self.root / "missing.zip"
        manifest = release.build(self.source, output)
        manifest["files"] = [entry for entry in manifest["files"] if entry["path"] != "main.py"]
        self.refresh_outer_checksum(output, manifest)
        with self.assertRaisesRegex(ValueError, "missing required"):
            release.verify(output)

    def test_checksum_sidecar_and_cli_exit_status(self):
        output = self.root / "checked.zip"
        release.build(self.source, output)
        command = [sys.executable, str(SPEC.origin), "--verify", str(output)]
        self.assertEqual(subprocess.run(command, capture_output=True).returncode, 0)
        output.with_suffix(".zip.sha256").write_text("incorrect", encoding="utf-8")
        failed = subprocess.run(command, capture_output=True, text=True)
        self.assertNotEqual(failed.returncode, 0)
        self.assertIn("checksum sidecar mismatch", failed.stderr)

    def test_manifest_paths_are_validated_before_any_extraction(self):
        output = self.root / "unsafe.zip"
        manifest = release.build(self.source, output)
        manifest["files"][0]["path"] = "../outside.txt"
        self.refresh_outer_checksum(output, manifest)
        with self.assertRaisesRegex(ValueError, "invalid manifest path"):
            release.verify(output)
        self.assertFalse((self.root / "outside.txt").exists())

    def test_prepublication_check_failure_keeps_existing_archive(self):
        output = self.root / "previous.zip"
        output.write_bytes(b"previous release")
        with patch.object(release, "_verify_contents", side_effect=ValueError("invalid candidate")):
            with self.assertRaisesRegex(ValueError, "invalid candidate"):
                release.build(self.source, output)
        self.assertEqual(output.read_bytes(), b"previous release")
