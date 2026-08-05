#!/usr/bin/env python3
"""Merge a vocabulary directory into a single monolith YAML file.

Useful for sharing or downstream consumption without directory traversal.
This script trusts its input; run validate.py first.

Usage: python scripts/generate_monolith.py vocabularies/{vocab_id} output/{vocab_id}_monolith.yml
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

import yaml

from models import Enumeration, Vocabulary

VOCAB_METADATA_FILENAME = "vocabulary_metadata.yml"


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


def build_monolith(vocab: Vocabulary, enumerations: list[Enumeration]) -> dict:
    return {
        "vocabulary": vocab.model_dump(mode="json", exclude_none=True),
        "enumerations": [e.model_dump(mode="json", exclude_none=True) for e in enumerations],
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("vocab_dir", type=Path, help="Path to vocabularies/{vocab_id}")
    parser.add_argument("output_path", type=Path, help="File to write the merged monolith YAML to")
    args = parser.parse_args()

    if not args.vocab_dir.is_dir():
        print(f"error: vocabulary directory not found: {args.vocab_dir}", file=sys.stderr)
        return 1

    vocab = load_vocabulary(args.vocab_dir)
    enumerations = load_enumerations(args.vocab_dir)
    monolith = build_monolith(vocab, enumerations)

    args.output_path.parent.mkdir(parents=True, exist_ok=True)
    with args.output_path.open("w") as f:
        yaml.safe_dump(monolith, f, sort_keys=False, allow_unicode=True, default_flow_style=False)

    n_concepts = sum(len(e["concepts"]) for e in monolith["enumerations"])
    print(f"wrote {len(monolith['enumerations'])} enumeration(s), {n_concepts} concept(s) to {args.output_path}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
