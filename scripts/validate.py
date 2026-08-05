#!/usr/bin/env python3
"""Validate a vocab-forge vocabulary directory.

Checks each YAML file against the Pydantic models in models.py (required
fields, CURIE format, replaced_by/deprecated consistency), then runs the
cross-file rules from DESIGN.md's Validation Rules table: id uniqueness and
prefix match, dangling parent_id/replaced_by references, circular and
overlong replacement chains, and mapping CURIE syntax.

Usage: python scripts/validate.py vocabularies/{vocab_id}
"""

from __future__ import annotations

import argparse
import re
import sys
from dataclasses import dataclass
from pathlib import Path

import yaml
from pydantic import ValidationError

from models import Concept, Enumeration, Vocabulary

VOCAB_METADATA_FILENAME = "vocabulary_metadata.yml"
MAPPING_CURIE_PATTERN = re.compile(r"^[A-Za-z][A-Za-z0-9]*:\S+$")


@dataclass
class Issue:
    severity: str  # "error" | "warning"
    location: str
    message: str

    def __str__(self) -> str:
        tag = "ERROR" if self.severity == "error" else "WARNING"
        return f"[{tag}] {self.location}: {self.message}"


def _load_yaml(path: Path, issues: list[Issue]) -> dict | None:
    try:
        data = yaml.safe_load(path.read_text())
    except yaml.YAMLError as exc:
        issues.append(Issue("error", str(path), f"invalid YAML: {exc}"))
        return None
    if data is None:
        data = {}
    if not isinstance(data, dict):
        issues.append(Issue("error", str(path), "top-level YAML content must be a mapping"))
        return None
    return data


def _record_validation_error(path: Path, exc: ValidationError, issues: list[Issue]) -> None:
    for err in exc.errors():
        loc = ".".join(str(p) for p in err["loc"])
        issues.append(Issue("error", str(path), f"{loc}: {err['msg']}"))


def load_vocabulary(vocab_dir: Path, issues: list[Issue]) -> Vocabulary | None:
    path = vocab_dir / VOCAB_METADATA_FILENAME
    if not path.exists():
        issues.append(Issue("error", str(path), f"{VOCAB_METADATA_FILENAME} is missing"))
        return None
    data = _load_yaml(path, issues)
    if data is None:
        return None
    try:
        return Vocabulary(**data)
    except ValidationError as exc:
        _record_validation_error(path, exc, issues)
        return None


def load_enumerations(vocab_dir: Path, issues: list[Issue]) -> list[tuple[Path, Enumeration]]:
    enumerations: list[tuple[Path, Enumeration]] = []
    for path in sorted(vocab_dir.glob("*.yml")):
        if path.name == VOCAB_METADATA_FILENAME:
            continue
        data = _load_yaml(path, issues)
        if data is None:
            continue
        try:
            enumerations.append((path, Enumeration(**data)))
        except ValidationError as exc:
            _record_validation_error(path, exc, issues)
    return enumerations


def validate_cross_references(
    vocab: Vocabulary | None,
    enumerations: list[tuple[Path, Enumeration]],
    issues: list[Issue],
) -> dict[str, tuple[Path, Concept]]:
    all_concepts: dict[str, tuple[Path, Concept]] = {}
    for path, enum in enumerations:
        for concept in enum.concepts:
            if concept.id in all_concepts:
                other_path, _ = all_concepts[concept.id]
                issues.append(
                    Issue(
                        "error",
                        f"{path}:{concept.id}",
                        f"duplicate id, already defined in {other_path}",
                    )
                )
                continue
            all_concepts[concept.id] = (path, concept)

    if vocab is not None:
        for cid, (path, _concept) in all_concepts.items():
            prefix = cid.split(":", 1)[0]
            if prefix != vocab.curie_prefix:
                issues.append(
                    Issue(
                        "error",
                        f"{path}:{cid}",
                        f"id prefix {prefix!r} does not match vocabulary curie_prefix {vocab.curie_prefix!r}",
                    )
                )

    for cid, (path, concept) in all_concepts.items():
        if concept.parent_id is not None and concept.parent_id not in all_concepts:
            issues.append(
                Issue(
                    "error",
                    f"{path}:{cid}",
                    f"parent_id {concept.parent_id} does not reference an existing concept",
                )
            )
        if concept.replaced_by is not None and concept.replaced_by not in all_concepts:
            issues.append(
                Issue(
                    "error",
                    f"{path}:{cid}",
                    f"replaced_by {concept.replaced_by} does not reference an existing concept",
                )
            )

    for cid, (path, concept) in all_concepts.items():
        for mapping in concept.mappings:
            if not MAPPING_CURIE_PATTERN.match(mapping.curie):
                issues.append(
                    Issue(
                        "warning",
                        f"{path}:{cid}",
                        f"mapping curie {mapping.curie!r} does not look like a syntactically valid CURIE",
                    )
                )

    _validate_replacement_chains(all_concepts, issues)

    return all_concepts


def _validate_replacement_chains(
    all_concepts: dict[str, tuple[Path, Concept]], issues: list[Issue]
) -> None:
    reported_cycles: set[frozenset[str]] = set()

    for cid, (path, concept) in sorted(all_concepts.items()):
        if concept.replaced_by is None:
            continue

        chain = [cid]
        current: str | None = concept.replaced_by
        status = "ok"
        while current is not None:
            if current not in all_concepts:
                status = "dangling"  # already reported as a dangling reference
                break
            if current in chain:
                chain.append(current)
                status = "cycle"
                break
            chain.append(current)
            current = all_concepts[current][1].replaced_by

        if status == "cycle":
            cycle_members = frozenset(chain[chain.index(chain[-1]) :])
            if cycle_members not in reported_cycles:
                reported_cycles.add(cycle_members)
                issues.append(
                    Issue(
                        "error",
                        f"{path}:{cid}",
                        f"circular replacement chain: {' -> '.join(chain)}",
                    )
                )
        elif status == "ok" and len(chain) > 2:
            issues.append(
                Issue(
                    "warning",
                    f"{path}:{cid}",
                    f"replacement chain longer than one hop: {' -> '.join(chain)}",
                )
            )


def validate_vocab_dir(vocab_dir: Path) -> list[Issue]:
    issues: list[Issue] = []
    vocab = load_vocabulary(vocab_dir, issues)
    enumerations = load_enumerations(vocab_dir, issues)
    validate_cross_references(vocab, enumerations, issues)
    return issues


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("vocab_dir", type=Path, help="Path to vocabularies/{vocab_id}")
    args = parser.parse_args()

    if not args.vocab_dir.is_dir():
        print(f"error: {args.vocab_dir} is not a directory", file=sys.stderr)
        return 1

    issues = validate_vocab_dir(args.vocab_dir)
    for issue in issues:
        print(issue)

    errors = [i for i in issues if i.severity == "error"]
    warnings = [i for i in issues if i.severity == "warning"]
    print()
    print(f"{len(errors)} error(s), {len(warnings)} warning(s)")

    return 1 if errors else 0


if __name__ == "__main__":
    sys.exit(main())
