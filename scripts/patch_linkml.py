#!/usr/bin/env python3
"""Rewrite a LinkML schema to use OBO CURIEs as permissible value keys.

Run after import_linkml.py, as a coordinated cut-over: for every enum that was
imported (i.e. has a matching {enum_name}.yml in vocab_dir), each permissible
value keyed by its original LinkML name is rewritten to be keyed by the
concept's OBO CURIE, with `title`/`meaning` added and the old key preserved
under `aliases`. This is a breaking change for any data using the old string
values — coordinate with downstream consumers before running.

Idempotent: a permissible value already keyed by a CURIE no longer matches any
concept's original linkml_name, so re-running only rewrites what's left stale.

Some permissible values that got imported (none of their values had `meaning`
at import time) still turn out to already be externally coded once you look
closer — e.g. their original LinkML key was itself a CURIE like `DUO:00000044`
even without a `meaning` field alongside it. Those shouldn't have been minted
a vocab-forge id in the first place. patch_linkml.py leaves any such
permissible value untouched (rather than clobbering it with our own CURIE) and
reports it as a conflict, so someone can manually remove the concept from the
vocabulary if that's the right call.

Enums are located across the given schema file plus every schema it locally
imports, recursively (same resolution as import_linkml.py: a plain import name
like `EnumFoo` resolves to `EnumFoo.yaml`/`.yml` next to the importing file;
CURIE-style imports like `linkml:types` are skipped). Each patched enum is
written back to whichever file actually defines it -- not the top-level schema
file -- so a schema split into one file per enum stays split, with only the
files that actually changed touched at all.

Usage: python scripts/patch_linkml.py <schema.yaml> vocabularies/{vocab_id}
"""

from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

import yaml
from pydantic import ValidationError

from models import Concept, Enumeration

VOCAB_METADATA_FILENAME = "vocabulary_metadata.yml"
_CURIE_LIKE_PATTERN = re.compile(r"^[A-Za-z][A-Za-z0-9_]*:\S+$")


def _resolve_import_path(import_name: str, base_dir: Path) -> Path | None:
    """A plain LinkML import name (no colon) resolves relative to the importing
    schema's own directory as {name}.yaml/.yml. A CURIE-style name like
    `linkml:types` refers to a standard/remote schema, not a local file."""
    if ":" in import_name:
        return None
    for suffix in (".yaml", ".yml"):
        candidate = base_dir / f"{import_name}{suffix}"
        if candidate.is_file():
            return candidate
    return None


def _load_schema_files(
    schema_path: Path,
    file_schemas: dict[Path, dict] | None = None,
    enum_file: dict[str, Path] | None = None,
) -> tuple[dict[Path, dict], dict[str, Path]]:
    """Recursively load schema_path and its local imports.

    Returns (file_schemas, enum_file): every loaded file's full parsed YAML
    keyed by resolved path, and which resolved path each enum name was found in.
    """
    file_schemas = file_schemas if file_schemas is not None else {}
    enum_file = enum_file if enum_file is not None else {}

    resolved_path = schema_path.resolve()
    if resolved_path in file_schemas:
        return file_schemas, enum_file

    schema = yaml.safe_load(schema_path.read_text()) or {}
    file_schemas[resolved_path] = schema

    for enum_name in schema.get("enums") or {}:
        enum_file.setdefault(enum_name, resolved_path)

    for import_name in schema.get("imports") or []:
        import_path = _resolve_import_path(import_name, schema_path.parent)
        if import_path is not None:
            _load_schema_files(import_path, file_schemas, enum_file)

    return file_schemas, enum_file


def _load_enumerations(vocab_dir: Path) -> dict[str, Enumeration]:
    """Already-imported enum YAML files in vocab_dir, keyed by linkml_enum_name."""
    enumerations: dict[str, Enumeration] = {}
    for path in vocab_dir.glob("*.yml"):
        if path.name == VOCAB_METADATA_FILENAME:
            continue
        data = yaml.safe_load(path.read_text()) or {}
        try:
            enumeration = Enumeration(**data)
        except ValidationError as exc:
            print(f"warning: skipping {path}, failed to parse: {exc}", file=sys.stderr)
            continue
        enumerations[enumeration.linkml_enum_name] = enumeration
    return enumerations


def _patched_permissible_value(old_key: str, old_pv: dict, concept: Concept) -> dict:
    new_pv: dict[str, object] = {"title": concept.display}
    for k, v in old_pv.items():
        if k not in ("title", "meaning", "aliases"):
            new_pv[k] = v
    new_pv["meaning"] = concept.id

    aliases = list(old_pv.get("aliases") or [])
    if old_key not in aliases:
        aliases.append(old_key)
    new_pv["aliases"] = aliases
    return new_pv


def _already_external_reason(old_key: str, old_pv: dict) -> str | None:
    """Why a permissible value looks like it's already externally coded, if at all."""
    if _CURIE_LIKE_PATTERN.match(old_key):
        return f"key {old_key!r} already looks like a CURIE"
    meaning = old_pv.get("meaning")
    if meaning:
        return f"already has meaning {meaning!r} in the schema"
    return None


def _patch_enum(
    enum_name: str,
    permissible_values: dict,
    enumeration: Enumeration,
    renamed: list[tuple[str, str, str]],
    unmatched: list[tuple[str, str]],
    conflicts: list[tuple[str, str, str]],
) -> dict:
    by_linkml_name = {c.linkml_name: c for c in enumeration.concepts}
    by_id = {c.id: c for c in enumeration.concepts}
    matched_names: set[str] = set()

    new_pvs: dict[str, object] = {}
    for old_key, old_pv in permissible_values.items():
        old_pv = old_pv or {}
        concept = by_linkml_name.get(old_key)
        if concept is not None:
            matched_names.add(concept.linkml_name)
            reason = _already_external_reason(old_key, old_pv)
            if reason:
                conflicts.append((enum_name, old_key, reason))
                new_pvs[old_key] = old_pv
                continue
            new_pvs[concept.id] = _patched_permissible_value(old_key, old_pv, concept)
            renamed.append((enum_name, old_key, concept.id))
            continue

        already_patched = by_id.get(old_key)
        if already_patched is not None:
            matched_names.add(already_patched.linkml_name)
        new_pvs[old_key] = old_pv

    for concept in enumeration.concepts:
        if concept.linkml_name not in matched_names:
            unmatched.append((enum_name, concept.linkml_name))

    return new_pvs


def run(
    schema_path: Path, vocab_dir: Path, dry_run: bool = False
) -> tuple[list[tuple[str, str, str]], list[tuple[str, str]], list[tuple[str, str, str]]]:
    file_schemas, enum_file = _load_schema_files(schema_path)
    enumerations = _load_enumerations(vocab_dir)

    renamed: list[tuple[str, str, str]] = []
    unmatched: list[tuple[str, str]] = []
    conflicts: list[tuple[str, str, str]] = []
    touched_files: set[Path] = set()

    for enum_name, enumeration in enumerations.items():
        if enum_name not in enum_file:
            continue
        file_path = enum_file[enum_name]
        schema = file_schemas[file_path]
        enum_def = schema["enums"][enum_name] or {}
        permissible_values = enum_def.get("permissible_values") or {}

        n_before = len(renamed)
        enum_def["permissible_values"] = _patch_enum(
            enum_name, permissible_values, enumeration, renamed, unmatched, conflicts
        )
        schema["enums"][enum_name] = enum_def
        if len(renamed) > n_before:
            touched_files.add(file_path)

    if not dry_run:
        for file_path in touched_files:
            with file_path.open("w") as f:
                yaml.safe_dump(
                    file_schemas[file_path], f, sort_keys=False, allow_unicode=True, default_flow_style=False
                )

    return renamed, unmatched, conflicts


def _print_report(
    renamed: list[tuple[str, str, str]],
    unmatched: list[tuple[str, str]],
    conflicts: list[tuple[str, str, str]],
    dry_run: bool,
) -> None:
    if renamed:
        heading = "Would rename" if dry_run else "Renamed"
        print(f"\n{heading} ({len(renamed)}):")
        for enum_name, old_key, new_id in renamed:
            print(f"   {enum_name}: {old_key} -> {new_id}")
    else:
        print("\nnothing to patch (already up to date, or nothing imported yet)")

    if unmatched:
        print(f"\n⚠️  No matching permissible_value in schema, left as-is ({len(unmatched)}):")
        for enum_name, linkml_name in unmatched:
            print(f"   {enum_name}: {linkml_name}")

    if conflicts:
        print(
            f"\n⚠️  Already externally coded, left as-is ({len(conflicts)}) — "
            "this concept probably shouldn't have been imported; consider removing it "
            "from the vocabulary:"
        )
        for enum_name, old_key, reason in conflicts:
            print(f"   {enum_name}: {old_key} ({reason})")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("schema", type=Path, help="Path to the LinkML schema YAML file")
    parser.add_argument("vocab_dir", type=Path, help="Path to vocabularies/{vocab_id}")
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Print the migration report without writing the schema file",
    )
    args = parser.parse_args()

    if not args.schema.is_file():
        print(f"error: schema file not found: {args.schema}", file=sys.stderr)
        return 1
    if not args.vocab_dir.is_dir():
        print(f"error: vocabulary directory not found: {args.vocab_dir}", file=sys.stderr)
        return 1

    renamed, unmatched, conflicts = run(args.schema, args.vocab_dir, dry_run=args.dry_run)
    _print_report(renamed, unmatched, conflicts, args.dry_run)
    return 0


if __name__ == "__main__":
    sys.exit(main())
