#!/usr/bin/env python3
"""Generate OMOP CDM vocabulary tables for a vocabulary.

Writes tab-delimited *.csv files (matching the real OHDSI Athena distribution
format, despite the .csv extension) to output_dir/{vocabulary_id}/:
  VOCABULARY.csv, CONCEPT.csv, CONCEPT_RELATIONSHIP.csv, CONCEPT_SYNONYM.csv,
  CONCEPT_ANCESTOR.csv

This script trusts its input; run validate.py first.

Assumptions worth knowing before loading this into a real OMOP instance:

- `concept_id` is derived from each concept's OBO numeric suffix (e.g.
  MYVO:0000042 -> 42), shifted by --concept-id-offset. This is only guaranteed
  unique within one vocabulary run.
- `domain_id` / `concept_class_id` are written the same for every concept
  (--domain-id, --concept-class-id). Like any local vocabulary, the target
  OMOP install needs matching DOMAIN / CONCEPT_CLASS rows before load.
- `vocabulary_concept_id` in VOCABULARY.csv is set to 0 ("no matching
  concept") — no self-referential CONCEPT row is minted for the vocabulary.
- External mappings (concept.mappings) are NOT written to CONCEPT_RELATIONSHIP.csv.
  This vocabulary never sits beside the real external vocabularies (SNOMED,
  ICD10, ...) in the same OMOP install — OMOP is just the ingest format for
  our own warehouse tooling — so there's no real concept_id to resolve those
  mappings against. SKOS mappings remain in the source YAML.
- `language_concept_id` in CONCEPT_SYNONYM.csv is resolved from a small
  built-in table (currently just English); anything else falls back to 0.

Usage: python scripts/generate_omop.py vocabularies/{vocab_id} output/omop
"""

from __future__ import annotations

import argparse
import csv
import sys
from datetime import date
from pathlib import Path

import yaml

from models import Concept, Enumeration, Vocabulary

VOCAB_METADATA_FILENAME = "vocabulary_metadata.yml"

EPOCH = date(1970, 1, 1)
FAR_FUTURE = date(2099, 12, 31)
UNMAPPED_CONCEPT_ID = 0
LANGUAGE_CONCEPT_IDS = {"en": 4180186}  # OMOP standard-vocabulary concept_id for English


def load_vocabulary(vocab_dir: Path) -> Vocabulary:
    data = yaml.safe_load((vocab_dir / VOCAB_METADATA_FILENAME).read_text())
    return Vocabulary(**data)


def load_enumerations(vocab_dir: Path) -> list[Enumeration]:
    enumerations = []
    for path in sorted(vocab_dir.glob("*.yml")):
        if path.name == VOCAB_METADATA_FILENAME:
            continue
        data = yaml.safe_load(path.read_text()) or {}
        enumerations.append(Enumeration(**data))
    return enumerations


def _omop_date(d: date) -> str:
    return d.strftime("%Y%m%d")


def _derive_concept_id(curie: str, offset: int) -> int:
    _, _, suffix = curie.partition(":")
    return int(suffix) + offset


def build_concept_ids(concepts: list[Concept], offset: int) -> dict[str, int]:
    return {c.id: _derive_concept_id(c.id, offset) for c in concepts}


def write_vocabulary_csv(path: Path, vocab: Vocabulary) -> None:
    with path.open("w", newline="") as f:
        writer = csv.writer(f, delimiter="\t")
        writer.writerow(
            ["vocabulary_id", "vocabulary_name", "vocabulary_reference", "vocabulary_version", "vocabulary_concept_id"]
        )
        writer.writerow([vocab.vocabulary_id, vocab.name, str(vocab.base_uri), vocab.version, UNMAPPED_CONCEPT_ID])


def write_concept_csv(
    path: Path,
    concepts: list[Concept],
    concept_ids: dict[str, int],
    vocab: Vocabulary,
    domain_id: str,
    concept_class_id: str,
) -> None:
    with path.open("w", newline="") as f:
        writer = csv.writer(f, delimiter="\t")
        writer.writerow(
            [
                "concept_id",
                "concept_name",
                "domain_id",
                "vocabulary_id",
                "concept_class_id",
                "standard_concept",
                "concept_code",
                "valid_start_date",
                "valid_end_date",
                "invalid_reason",
            ]
        )
        for c in concepts:
            start = c.created_at or EPOCH
            writer.writerow(
                [
                    concept_ids[c.id],
                    c.display,
                    domain_id,
                    vocab.vocabulary_id,
                    concept_class_id,
                    "",
                    c.id,
                    _omop_date(start),
                    _omop_date(FAR_FUTURE),
                    "D" if c.deprecated else "",
                ]
            )


def build_relationship_rows(concepts: list[Concept], concept_ids: dict[str, int]) -> list[tuple[int, int, str]]:
    rows: list[tuple[int, int, str]] = []
    for c in concepts:
        cid = concept_ids[c.id]

        if c.parent_id and c.parent_id in concept_ids:
            pid = concept_ids[c.parent_id]
            rows.append((cid, pid, "Is a"))
            rows.append((pid, cid, "Subsumes"))

        if c.replaced_by and c.replaced_by in concept_ids:
            rid = concept_ids[c.replaced_by]
            rows.append((cid, rid, "Concept replaced by"))
            rows.append((rid, cid, "Concept replaces"))

    return rows


def write_concept_relationship_csv(path: Path, rows: list[tuple[int, int, str]]) -> None:
    with path.open("w", newline="") as f:
        writer = csv.writer(f, delimiter="\t")
        writer.writerow(
            ["concept_id_1", "concept_id_2", "relationship_id", "valid_start_date", "valid_end_date", "invalid_reason"]
        )
        for cid1, cid2, rel in rows:
            writer.writerow([cid1, cid2, rel, _omop_date(EPOCH), _omop_date(FAR_FUTURE), ""])


def write_concept_synonym_csv(path: Path, concepts: list[Concept], concept_ids: dict[str, int]) -> None:
    with path.open("w", newline="") as f:
        writer = csv.writer(f, delimiter="\t")
        writer.writerow(["concept_id", "concept_synonym_name", "language_concept_id"])
        for c in concepts:
            for syn in c.synonyms:
                lang_id = LANGUAGE_CONCEPT_IDS.get((syn.language or "").lower(), UNMAPPED_CONCEPT_ID)
                writer.writerow([concept_ids[c.id], syn.label, lang_id])


def build_ancestor_rows(concepts: list[Concept], concept_ids: dict[str, int]) -> list[tuple[int, int, int]]:
    """Transitive closure of the single-parent hierarchy, including self-rows at depth 0."""
    parent_of = {c.id: c.parent_id for c in concepts}
    rows: list[tuple[int, int, int]] = []

    for c in concepts:
        descendant_id = concept_ids[c.id]
        depth = 0
        current = c.id
        visited = {current}
        while True:
            rows.append((concept_ids[current], descendant_id, depth))
            parent = parent_of.get(current)
            if not parent or parent not in concept_ids or parent in visited:
                break
            visited.add(parent)
            current = parent
            depth += 1

    return rows


def write_concept_ancestor_csv(path: Path, rows: list[tuple[int, int, int]]) -> None:
    with path.open("w", newline="") as f:
        writer = csv.writer(f, delimiter="\t")
        writer.writerow(
            ["ancestor_concept_id", "descendant_concept_id", "min_levels_of_separation", "max_levels_of_separation"]
        )
        for ancestor_id, descendant_id, depth in rows:
            writer.writerow([ancestor_id, descendant_id, depth, depth])


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("vocab_dir", type=Path, help="Path to vocabularies/{vocab_id}")
    parser.add_argument("output_dir", type=Path, help="Root directory; tables are written under {output_dir}/{vocabulary_id}/")
    parser.add_argument(
        "--concept-id-offset",
        type=int,
        default=0,
        help="Added to each concept's numeric OBO suffix to form its OMOP concept_id (default: 0)",
    )
    parser.add_argument("--domain-id", default="Observation", help="OMOP domain_id written for every concept (default: Observation)")
    parser.add_argument(
        "--concept-class-id", default="Undefined", help="OMOP concept_class_id written for every concept (default: Undefined)"
    )
    args = parser.parse_args()

    if not args.vocab_dir.is_dir():
        print(f"error: vocabulary directory not found: {args.vocab_dir}", file=sys.stderr)
        return 1

    vocab = load_vocabulary(args.vocab_dir)
    enumerations = load_enumerations(args.vocab_dir)
    concepts = [c for enum in enumerations for c in enum.concepts]
    concept_ids = build_concept_ids(concepts, args.concept_id_offset)

    out_dir = args.output_dir / vocab.vocabulary_id
    out_dir.mkdir(parents=True, exist_ok=True)

    write_vocabulary_csv(out_dir / "VOCABULARY.csv", vocab)
    write_concept_csv(out_dir / "CONCEPT.csv", concepts, concept_ids, vocab, args.domain_id, args.concept_class_id)

    relationship_rows = build_relationship_rows(concepts, concept_ids)
    write_concept_relationship_csv(out_dir / "CONCEPT_RELATIONSHIP.csv", relationship_rows)

    write_concept_synonym_csv(out_dir / "CONCEPT_SYNONYM.csv", concepts, concept_ids)

    ancestor_rows = build_ancestor_rows(concepts, concept_ids)
    write_concept_ancestor_csv(out_dir / "CONCEPT_ANCESTOR.csv", ancestor_rows)

    print(f"wrote {len(concepts)} concepts to {out_dir}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
