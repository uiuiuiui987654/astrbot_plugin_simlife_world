"""Build a reproducible plugin ZIP and SHA-256 manifest without local runtime data.

    python tools/build_release.py --output dist/simlife-v3.0.0-candidate.zip
    python tools/build_release.py --kind runtime --output dist/simlife-v3.0.0-install.zip
    python tools/build_release.py --verify dist/simlife-v3.0.0-install.zip

The package includes development sources and tests as well as runtime assets.
Only the explicitly listed project directories and root files are shipped.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import tempfile
import zipfile
from pathlib import Path, PurePosixPath

ROOT = Path(__file__).resolve().parents[1]
DIRECTORIES = frozenset({"core", "views", "templates", "docs", "tools", "tests", ".github", ".astrbot-plugin"})
ROOT_FILES = frozenset({
    "__init__.py", "main.py", "metadata.yaml", "_conf_schema.json", "requirements.txt",
    "pyproject.toml", "README.md", "ARCHITECTURE.md", "CHANGELOG.md", "LICENSE", "NOTICE.md", "logo.png",
})
REQUIRED = frozenset({
    "__init__.py", "main.py", "metadata.yaml", "_conf_schema.json", "requirements.txt", "LICENSE",
    "README.md", "core/__init__.py", "views/life/index.html", "views/life/app.js", "views/life/style.css",
})
EXCLUDED_DIRS = frozenset({"__pycache__", "node_modules", "backups", "venv", "env"})
EXCLUDED_SUFFIXES = frozenset({".pyc", ".pyo", ".log", ".tmp", ".bak", ".zip"})


def _included_in_kind(relative: str, kind: str) -> bool:
    return kind == "full" or (
        relative.split("/")[0] not in {"tests", "tools", ".github"}
        and relative != "pyproject.toml" and not relative.startswith("views/life/src/")
    )


def _package_path(relative: PurePosixPath) -> bool:
    return (
        (relative.parts[0] in DIRECTORIES or relative.as_posix() in ROOT_FILES)
        and not any(part in EXCLUDED_DIRS or part.startswith(".") for part in relative.parts[1:])
        and relative.suffix.lower() not in EXCLUDED_SUFFIXES
        and ".bak-" not in relative.name and not relative.name.endswith("~")
    )


def release_files(source: Path, *, kind: str = "full") -> list[Path]:
    if kind not in {"full", "runtime"}:
        raise ValueError("package kind must be full or runtime")
    selected = []
    for path in sorted(source.rglob("*")):
        relative = path.relative_to(source)
        if not _package_path(PurePosixPath(relative.as_posix())):
            continue
        if not _included_in_kind(relative.as_posix(), kind):
            continue
        # Check every component so directory junctions/symlinks cannot pull in external files.
        if any(parent.is_symlink() or getattr(parent, "is_junction", lambda: False)()
               for parent in (path, *path.parents) if parent != source and source in parent.parents):
            raise ValueError(f"release source contains a link: {relative}")
        if not path.is_file():
            continue
        selected.append(relative)
    missing = REQUIRED - {path.as_posix() for path in selected}
    if missing:
        raise ValueError("missing release files: " + ", ".join(sorted(missing)))
    return selected


def _verify_contents(output: Path, manifest: dict) -> None:
    """Check every archive entry; never extract paths supplied by a manifest."""
    if not isinstance(manifest, dict):
        raise ValueError("manifest must be an object")
    name = manifest.get("name")
    kind = manifest.get("kind", "full")  # Accept manifests from earlier builds.
    if not isinstance(name, str) or not re.fullmatch(r"[A-Za-z0-9_]+", name):
        raise ValueError("invalid manifest name")
    if kind not in {"full", "runtime"}:
        raise ValueError("invalid manifest kind")
    records = manifest.get("files")
    if not isinstance(records, list):
        raise ValueError("manifest files must be a list")
    expected = {}
    for record in records:
        if not isinstance(record, dict):
            raise ValueError("invalid file record")
        relative = record.get("path")
        if (not isinstance(relative, str) or not relative or "\\" in relative or ":" in relative
                or PurePosixPath(relative).is_absolute()
                or any(part in {"", ".", ".."} for part in relative.split("/"))):
            raise ValueError("invalid manifest path")
        if relative in expected:
            raise ValueError("duplicate manifest path")
        if not _package_path(PurePosixPath(relative)):
            raise ValueError("non-release file in package")
        if not _included_in_kind(relative, kind):
            raise ValueError("development file in runtime package")
        expected[relative] = record
    if REQUIRED - expected.keys():
        raise ValueError("missing required archive files")
    with zipfile.ZipFile(output) as archive:
        entries = archive.infolist()
        names = [entry.filename for entry in entries]
        if len(names) != len(set(names)):
            raise ValueError("duplicate archive entry")
        if set(names) != {f"{name}/{relative}" for relative in expected}:
            raise ValueError("archive entries differ from manifest")
        if archive.testzip() is not None:
            raise ValueError("archive CRC check failed")
        for relative, record in expected.items():
            data = archive.read(f"{name}/{relative}")
            if len(data) != record.get("bytes") or hashlib.sha256(data).hexdigest() != record.get("sha256"):
                raise ValueError(f"file checksum mismatch: {relative}")
        metadata = archive.read(f"{name}/metadata.yaml").decode("utf-8")
        if (not re.search(r"^name:\s*" + re.escape(name) + r"\s*$", metadata, re.MULTILINE)
                or not re.search(r"^version:\s*" + re.escape(str(manifest.get("version"))) + r"\s*$", metadata, re.MULTILINE)):
            raise ValueError("manifest metadata differs from package")


def verify(output: Path) -> dict:
    output = Path(output)
    manifest = json.loads(output.with_suffix(".manifest.json").read_text(encoding="utf-8"))
    if not isinstance(manifest, dict):
        raise ValueError("manifest must be an object")
    digest = hashlib.sha256(output.read_bytes()).hexdigest()
    if (manifest.get("archive") != output.name or manifest.get("bytes") != output.stat().st_size
            or manifest.get("sha256") != digest):
        raise ValueError("archive checksum or identity mismatch")
    checksum = output.with_suffix(".zip.sha256").read_text(encoding="utf-8").strip()
    if checksum != f"{digest}  {output.name}":
        raise ValueError("checksum sidecar mismatch")
    _verify_contents(output, manifest)
    return manifest


def build(source: Path, output: Path, *, kind: str = "full") -> dict:
    source, output = source.resolve(), output.resolve()
    if output.suffix.lower() != ".zip":
        raise ValueError("output must be a .zip file")
    if output.is_relative_to(source) and output.relative_to(source).parts[0] in DIRECTORIES:
        raise ValueError("write release artifacts outside packaged source directories")
    metadata = (source / "metadata.yaml").read_text(encoding="utf-8")
    name = re.search(r"^name:\s*([A-Za-z0-9_]+)\s*$", metadata, re.MULTILINE)
    version = re.search(r"^version:\s*(v\d+\.\d+\.\d+(?:[-.][A-Za-z0-9]+)*)\s*$", metadata, re.MULTILINE)
    if not name or not version:
        raise ValueError("metadata.yaml needs a valid name and version")
    paths = release_files(source, kind=kind)
    output.parent.mkdir(parents=True, exist_ok=True)
    records = []
    with tempfile.NamedTemporaryFile(dir=output.parent, suffix=".tmp", delete=False) as handle:
        temporary = Path(handle.name)
    try:
        with zipfile.ZipFile(temporary, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=9) as archive:
            for relative in paths:
                content = (source / relative).read_bytes()
                entry = zipfile.ZipInfo(f"{name[1]}/{relative.as_posix()}", date_time=(2020, 1, 1, 0, 0, 0))
                entry.compress_type = zipfile.ZIP_DEFLATED
                entry.create_system = 3
                entry.external_attr = 0o100644 << 16
                archive.writestr(entry, content, compresslevel=9)
                records.append({"path": relative.as_posix(), "bytes": len(content),
                                "sha256": hashlib.sha256(content).hexdigest()})
        _verify_contents(temporary, {"name": name[1], "version": version[1], "kind": kind, "files": records})
        temporary.replace(output)
    finally:
        temporary.unlink(missing_ok=True)
    manifest = {
        "name": name[1], "version": version[1], "kind": kind, "archive": output.name,
        "sha256": hashlib.sha256(output.read_bytes()).hexdigest(),
        "bytes": output.stat().st_size, "files": records,
    }
    output.with_suffix(".manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    output.with_suffix(".zip.sha256").write_text(f"{manifest['sha256']}  {output.name}\n", encoding="utf-8")
    return manifest


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    action = parser.add_mutually_exclusive_group(required=True)
    action.add_argument("--output", type=Path)
    action.add_argument("--verify", type=Path, help="verify an existing ZIP and its two sidecars")
    parser.add_argument("--kind", choices=("full", "runtime"), default="full")
    args = parser.parse_args()
    try:
        result = verify(args.verify) if args.verify else build(ROOT, args.output, kind=args.kind)
    except (OSError, ValueError, zipfile.BadZipFile) as exc:
        parser.exit(1, f"release check failed: {exc}\n")
    print(f"{args.verify or args.output}: {len(result['files'])} files, {result['bytes']} bytes")
    print(f"SHA-256: {result['sha256']}")


if __name__ == "__main__":
    main()
