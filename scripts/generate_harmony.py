#!/usr/bin/env python3
"""Generate a harmony CSV mapping each concept's original LinkML permissible
value name to its vocab-forge CURIE, for downstream data harmonization.

One row per concept, across every enumeration in the vocabulary:

  local_code          concept.linkml_name (the original LinkML permissible_value key)
  text                concept.display
  table_name          the enum's linkml_enum_name
  parent_varname      (always blank)
  local_code_system   the enum's linkml_enum_name (same as table_name)
  code                concept.id (the vocab-forge CURIE)
  display             concept.display (same as text)
  code_system         vocabulary_metadata.yml's fhir_system
  comment             (always blank)

A true comma-delimited CSV (unlike the OMOP output, which is tab-delimited to
match the real Athena distribution format).

This script trusts its input; run validate.py first.

Usage: python scripts/generate_harmony.py vocabularies/{vocab_id} output
"""

from __future__ import annotations

import argparse
import csv
import sys
from pathlib import Path

import yaml

from models import Concept, Enumeration, Vocabulary

VOCAB_METADATA_FILENAME = "vocabulary_metadata.yml"

HARMONY_HEADER = [
    "local_code",
    "text",
    "table_name",
    "parent_varname",
    "local_code_system",
    "code",
    "display",
    "code_system",
    "comment",
]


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


def _harmony_row(concept: Concept, enum: Enumeration, code_system: str) -> list[str]:
    return [
        concept.linkml_name,
        concept.display,
        enum.linkml_enum_name,
        "",
        enum.linkml_enum_name,
        concept.id,
        concept.display,
        code_system,
        "",
    ]


def write_harmony_csv(path: Path, vocab: Vocabulary, enumerations: list[Enumeration]) -> int:
    code_system = str(vocab.fhir_system)
    n = 0
    with path.open("w", newline="") as f:
        writer = csv.writer(f)
        writer.writerow(HARMONY_HEADER)
        for enum in enumerations:
            for concept in enum.concepts:
                writer.writerow(_harmony_row(concept, enum, code_system))
                n += 1
    return n


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("vocab_dir", type=Path, help="Path to vocabularies/{vocab_id}")
    parser.add_argument("output_dir", type=Path, help="Directory to write {vocabulary_id}_harmony.csv into")
    args = parser.parse_args()

    if not args.vocab_dir.is_dir():
        print(f"error: vocabulary directory not found: {args.vocab_dir}", file=sys.stderr)
        return 1

    vocab = load_vocabulary(args.vocab_dir)
    enumerations = load_enumerations(args.vocab_dir)

    args.output_dir.mkdir(parents=True, exist_ok=True)
    out_path = args.output_dir / f"{vocab.vocabulary_id}_harmony.csv"
    n = write_harmony_csv(out_path, vocab, enumerations)

    print(f"wrote {out_path} ({n} rows)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
