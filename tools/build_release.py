"""Build a reproducible plugin ZIP and SHA-256 manifest without local runtime data.

    python tools/build_release.py --output dist/simlife-v3.0.0-candidate.zip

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
from pathlib import Path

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


def release_files(source: Path) -> list[Path]:
    selected = []
    for path in sorted(source.rglob("*")):
        relative = path.relative_to(source)
        if relative.parts[0] not in DIRECTORIES and relative.as_posix() not in ROOT_FILES:
            continue
        # Check every component so directory junctions/symlinks cannot pull in external files.
        if any(parent.is_symlink() or getattr(parent, "is_junction", lambda: False)()
               for parent in (path, *path.parents) if parent != source and source in parent.parents):
            raise ValueError(f"release source contains a link: {relative}")
        if not path.is_file():
            continue
        if any(part in EXCLUDED_DIRS or part.startswith(".") for part in relative.parts[1:]):
            continue
        if path.suffix.lower() in EXCLUDED_SUFFIXES or ".bak-" in path.name or path.name.endswith("~"):
            continue
        selected.append(relative)
    missing = REQUIRED - {path.as_posix() for path in selected}
    if missing:
        raise ValueError("missing release files: " + ", ".join(sorted(missing)))
    return selected


def build(source: Path, output: Path) -> dict:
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
    paths = release_files(source)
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
        temporary.replace(output)
    finally:
        temporary.unlink(missing_ok=True)
    manifest = {
        "name": name[1], "version": version[1], "archive": output.name,
        "sha256": hashlib.sha256(output.read_bytes()).hexdigest(),
        "bytes": output.stat().st_size, "files": records,
    }
    output.with_suffix(".manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    output.with_suffix(".zip.sha256").write_text(f"{manifest['sha256']}  {output.name}\n", encoding="utf-8")
    return manifest


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    result = build(ROOT, args.output)
    print(f"{args.output}: {len(result['files'])} files, {result['bytes']} bytes")
    print(f"SHA-256: {result['sha256']}")


if __name__ == "__main__":
    main()
