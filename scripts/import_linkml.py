#!/usr/bin/env python3
"""Bootstrap a vocab-forge vocabulary directory from a local LinkML schema.

Enums are collected from the given schema file plus every schema it locally
imports, recursively (LinkML's `imports:` list) -- e.g. `imports: [EnumFoo]`
resolves to `EnumFoo.yaml`/`.yml` next to the importing file. CURIE-style
imports like `linkml:types` refer to standard/remote schemas, not local
files, and are skipped without comment; anything else that fails to resolve
is flagged in the report as a possible path/naming mismatch.

For each enum collected this way, classifies it by whether its permissible
values already carry a `meaning`:

  - none have a meaning   -> imported; concepts written with auto-assigned OBO IDs
  - all have a meaning    -> skipped, already externally coded
  - some have a meaning   -> skipped with a loud warning, needs manual review

Idempotent: an enum is skipped if `{vocab_dir}/{enum_name}.yml` already exists.

If vocab_dir has no vocabulary_metadata.yml yet, one is scaffolded with
placeholder values instead of importing anything -- fields that can't be
guessed are left as literal "TODO" and flagged. Fill those in for real and
run the import again.

Usage: python scripts/import_linkml.py <schema.yaml> vocabularies/{vocab_id}
"""

from __future__ import annotations

import argparse
import itertools
import os
import re
import sys
from datetime import date
from pathlib import Path

import yaml
from models import Concept, Enumeration, Mapping, Vocabulary
from pydantic import ValidationError

VOCAB_METADATA_FILENAME = "vocabulary_metadata.yml"


def _max_existing_concept_number(vocab_dir: Path, curie_prefix: str) -> int:
    """Scan every enum YAML in vocab_dir for the highest assigned OBO number."""
    pattern = re.compile(rf"^{re.escape(curie_prefix)}:(\d{{7}})$")
    max_n = 0
    for path in vocab_dir.glob("*.yml"):
        if path.name == VOCAB_METADATA_FILENAME:
            continue
        data = yaml.safe_load(path.read_text()) or {}
        for concept in data.get("concepts") or []:
            cid = concept.get("id") if isinstance(concept, dict) else None
            match = pattern.match(cid) if cid else None
            if match:
                max_n = max(max_n, int(match.group(1)))
    return max_n


def _next_id_counter(vocab_dir: Path, curie_prefix: str) -> itertools.count:
    return itertools.count(
        start=_max_existing_concept_number(vocab_dir, curie_prefix) + 1
    )


def _classify(permissible_values: dict) -> str:
    """Return 'import', 'external', or 'mixed' per the Enum Classification table."""
    with_meaning = [
        k
        for k, v in permissible_values.items()
        if isinstance(v, dict) and v.get("meaning")
    ]
    n_total = len(permissible_values)
    n_with_meaning = len(with_meaning)
    if n_total > 0 and n_with_meaning == n_total:
        return "external"
    if n_with_meaning > 0:
        return "mixed"
    return "import"


def _build_concepts(
    permissible_values: dict,
    curie_prefix: str,
    next_id: itertools.count,
    created_by: str,
) -> list[Concept]:
    concepts = []
    for pv_key, pv in permissible_values.items():
        pv = pv or {}
        title = pv.get("title")
        meaning = pv.get("meaning")
        concepts.append(
            Concept(
                id=f"{curie_prefix}:{next(next_id):07d}",
                linkml_name=pv_key,
                display=title or pv_key,
                description=pv.get("description"),
                mappings=[Mapping(relationship="exact_match", curie=meaning)]
                if meaning
                else [],
                created_at=date.today(),
                created_by=created_by,
            )
        )
    return concepts


def _concept_to_dict(concept: Concept) -> dict:
    d: dict[str, object] = {
        "id": concept.id,
        "linkml_name": concept.linkml_name,
        "display": concept.display,
    }
    if concept.description is not None:
        d["description"] = concept.description
    d["parent_id"] = concept.parent_id
    if concept.relationship is not None:
        d["relationship"] = concept.relationship
    if concept.synonyms:
        d["synonyms"] = [s.model_dump(exclude_none=True) for s in concept.synonyms]
    if concept.mappings:
        d["mappings"] = [m.model_dump() for m in concept.mappings]
    d["deprecated"] = concept.deprecated
    d["replaced_by"] = concept.replaced_by
    if concept.created_at is not None:
        d["created_at"] = concept.created_at
    if concept.created_by is not None:
        d["created_by"] = concept.created_by
    return d


def _write_enumeration(path: Path, enumeration: Enumeration) -> None:
    if len(enumeration.concepts) > 0:
        d: dict[str, object] = {
            "linkml_enum_name": enumeration.linkml_enum_name,
            "display": enumeration.display,
        }
        if enumeration.description is not None:
            d["description"] = enumeration.description
        if enumeration.default_relationship is not None:
            d["default_relationship"] = enumeration.default_relationship
        d["concepts"] = [_concept_to_dict(c) for c in enumeration.concepts]

        with path.open("w") as f:
            yaml.safe_dump(
                d, f, sort_keys=False, allow_unicode=True, default_flow_style=False
            )


def _default_created_by() -> str:
    return (
        os.environ.get("GITHUB_ACTOR")
        or os.environ.get("USER")
        or os.environ.get("USERNAME")
        or "unknown"
    )


def _load_vocabulary(vocab_dir: Path) -> Vocabulary:
    data = yaml.safe_load((vocab_dir / VOCAB_METADATA_FILENAME).read_text())
    return Vocabulary(**data)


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


def _load_schema_enums(
    schema_path: Path,
    seen: set[Path] | None = None,
    unresolved: list[str] | None = None,
) -> dict:
    """Merge `enums:` from schema_path and every locally-resolvable import, recursively."""
    seen = seen if seen is not None else set()
    unresolved = unresolved if unresolved is not None else []

    resolved_path = schema_path.resolve()
    if resolved_path in seen:
        return {}
    seen.add(resolved_path)

    schema = yaml.safe_load(schema_path.read_text()) or {}
    enums = dict(schema.get("enums") or {})

    for import_name in schema.get("imports") or []:
        import_path = _resolve_import_path(import_name, schema_path.parent)
        if import_path is None:
            if ":" not in import_name:
                unresolved.append(import_name)
            continue
        enums.update(_load_schema_enums(import_path, seen, unresolved))

    return enums


def run(
    schema_path: Path, vocab: Vocabulary, vocab_dir: Path, created_by: str
) -> dict[str, list]:
    unresolved_imports: list[str] = []
    enums = _load_schema_enums(schema_path, unresolved=unresolved_imports)

    next_id = _next_id_counter(vocab_dir, vocab.curie_prefix)
    report: dict[str, list] = {
        "imported": [],
        "external": [],
        "mixed": [],
        "exists": [],
        "unresolved_imports": unresolved_imports,
    }

    for enum_name in enums:
        target_path = vocab_dir / f"{enum_name}.yml"
        if target_path.exists():
            report["exists"].append(enum_name)
            continue

        enum_def = enums[enum_name] or {}
        permissible_values = enum_def.get("permissible_values") or {}
        classification = _classify(permissible_values)

        if classification == "external":
            report["external"].append(enum_name)
            continue
        if classification == "mixed":
            n_with = sum(
                1
                for v in permissible_values.values()
                if isinstance(v, dict) and v.get("meaning")
            )
            report["mixed"].append((enum_name, n_with, len(permissible_values)))
            continue

        concepts = _build_concepts(
            permissible_values, vocab.curie_prefix, next_id, created_by
        )
        enumeration = Enumeration(
            linkml_enum_name=enum_name,
            display=enum_def.get("title") or enum_name,
            description=enum_def.get("description"),
            concepts=concepts,
        )
        _write_enumeration(target_path, enumeration)
        report["imported"].append((enum_name, len(concepts)))

    return report


def _print_report(report: dict[str, list]) -> None:
    skipped_imports = 0
    if report["imported"]:
        print(f"\n✅ Imported ({len(report['imported'])}):")
        for name, n in report["imported"]:
            if n > 0:
                print(f"   {name}: {n} concept(s)")
            else:
                skipped_imports += 1

    if report["external"]:
        print(f"\n⏭️  Skipped, external ({len(report['external'])}):")
        for name in report["external"]:
            print(f"   {name}: all permissible values already have a meaning")

    if report["mixed"]:
        print(f"\n⚠️  Skipped, mixed — needs manual review ({len(report['mixed'])}):")
        for name, n_with, n_total in report["mixed"]:
            print(f"   {name}: {n_with}/{n_total} permissible values have a meaning")
        for name, n in report["imported"]:
            if n == 0:
                print(f"   {name}: no concepts to import")

    if report["exists"]:
        print(f"\n⏭️  Skipped, already imported ({len(report['exists'])}):")
        for name in report["exists"]:
            print(f"   {name}: {name}.yml already exists")

    if report["unresolved_imports"]:
        print(
            f"\n⚠️  Could not resolve these imports to a local file, skipped "
            f"({len(report['unresolved_imports'])}) — check the name/path if you "
            "expected enums from here:"
        )
        for name in report["unresolved_imports"]:
            print(f"   {name}")

    if not any(report.values()):
        print("\nno enums found in schema")


_SCAFFOLD_FIELDS_TO_FILL = [
    ("name", "human-readable name for this vocabulary"),
    ("description", "one or two sentences describing what this vocabulary covers"),
    ("base_uri", "e.g. https://example.org/vocab/{vocab_id}/"),
    (
        "curie_prefix",
        "confirm/adjust the suggested prefix -- must be unique across your vocabularies",
    ),
    ("fhir_system", "e.g. https://example.org/fhir/CodeSystem/{vocab_id}"),
]


def _scaffold_vocabulary_metadata(vocab_dir: Path) -> Path:
    vocab_id = vocab_dir.name
    curie_guess = re.sub(r"[^A-Za-z0-9]", "", vocab_id).upper() or "TODO"
    content = (
        "# Generated by import_linkml.py -- this is a starting scaffold, not a\n"
        "# finished vocabulary_metadata.yml. Fill in every TODO before importing again.\n"
        "\n"
        f"vocabulary_id: {vocab_id}\n"
        "name: TODO  # Human-readable name for this vocabulary\n"
        "description: TODO  # One or two sentences describing what this vocabulary covers\n"
        f"base_uri: TODO  # e.g. https://example.org/vocab/{vocab_id}/\n"
        f"curie_prefix: {curie_guess}  # TODO: confirm -- must be unique across your vocabularies\n"
        f"fhir_system: TODO  # e.g. https://example.org/fhir/CodeSystem/{vocab_id}\n"
        'version: "0.1.0"\n'
    )
    path = vocab_dir / VOCAB_METADATA_FILENAME
    path.write_text(content)
    return path


def _print_scaffold_notice(path: Path, vocab_id: str) -> None:
    print(f"Created {path} -- a starting scaffold, not ready to use yet.")
    print("\nBefore running import again, fill in these fields:")
    for field, hint in _SCAFFOLD_FIELDS_TO_FILL:
        print(f"  - {field:<13} {hint.format(vocab_id=vocab_id)}")
    print(
        f'\nvocabulary_id ({vocab_id!r}) and version ("0.1.0") were pre-filled as '
        "reasonable defaults -- adjust if needed."
    )


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("schema", type=Path, help="Path to the LinkML schema YAML file")
    parser.add_argument("vocab_dir", type=Path, help="Path to vocabularies/{vocab_id}")
    parser.add_argument(
        "--created-by",
        default=None,
        help="Value written to each imported concept's created_by "
        "(default: $GITHUB_ACTOR, then $USER/$USERNAME, then 'unknown')",
    )
    args = parser.parse_args()

    if not args.schema.is_file():
        print(f"error: schema file not found: {args.schema}", file=sys.stderr)
        return 1

    args.vocab_dir.mkdir(parents=True, exist_ok=True)

    vocab_metadata_path = args.vocab_dir / VOCAB_METADATA_FILENAME
    if not vocab_metadata_path.is_file():
        _scaffold_vocabulary_metadata(args.vocab_dir)
        _print_scaffold_notice(vocab_metadata_path, args.vocab_dir.name)
        return 1

    try:
        vocab = _load_vocabulary(args.vocab_dir)
    except ValidationError as exc:
        print(
            f"error: {vocab_metadata_path} isn't filled in correctly yet:",
            file=sys.stderr,
        )
        for err in exc.errors():
            loc = ".".join(str(p) for p in err["loc"])
            print(f"  - {loc}: {err['msg']}", file=sys.stderr)
        print(
            f"\nFinish editing {vocab_metadata_path}, then run import again.",
            file=sys.stderr,
        )
        return 1

    created_by = args.created_by or _default_created_by()
    report = run(args.schema, vocab, args.vocab_dir, created_by)
    _print_report(report)
    return 0


if __name__ == "__main__":
    sys.exit(main())
