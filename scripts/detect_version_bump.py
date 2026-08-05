#!/usr/bin/env python3
"""Detect vocabularies whose `version` field changed between two git refs.

For every vocabularies/{vocab_id}/vocabulary_metadata.yml present in the
current working tree, compares its `version` field against the same file's
content at OLD_REF. Prints one line per vocab whose version changed:
"{vocab_id} {old_version} {new_version}" (old_version is "-" if the file
didn't exist at OLD_REF, e.g. a brand-new vocabulary). No output means
nothing changed. Used by CI to decide whether a push should cut a release.

Usage: python scripts/detect_version_bump.py <old_ref>
"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import yaml

VOCAB_METADATA_FILENAME = "vocabulary_metadata.yml"


def _version_at_ref(ref: str, path: str) -> str | None:
    result = subprocess.run(["git", "show", f"{ref}:{path}"], capture_output=True, text=True)
    if result.returncode != 0:
        return None
    data = yaml.safe_load(result.stdout) or {}
    version = data.get("version")
    return str(version) if version is not None else None


def main() -> int:
    if len(sys.argv) != 2:
        print("usage: detect_version_bump.py <old_ref>", file=sys.stderr)
        return 2
    old_ref = sys.argv[1]

    vocabularies_dir = Path("vocabularies")
    if not vocabularies_dir.is_dir():
        return 0

    for vocab_dir in sorted(vocabularies_dir.iterdir()):
        metadata_path = vocab_dir / VOCAB_METADATA_FILENAME
        if not metadata_path.is_file():
            continue

        new_data = yaml.safe_load(metadata_path.read_text()) or {}
        new_version = new_data.get("version")
        if new_version is None:
            continue
        new_version = str(new_version)

        rel_path = f"vocabularies/{vocab_dir.name}/{VOCAB_METADATA_FILENAME}"
        old_version = _version_at_ref(old_ref, rel_path)

        if old_version != new_version:
            print(f"{vocab_dir.name} {old_version or '-'} {new_version}")

    return 0


if __name__ == "__main__":
    sys.exit(main())
