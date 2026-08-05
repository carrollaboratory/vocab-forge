#!/usr/bin/env python3
"""Generate a FHIR CodeSystem resource for a vocabulary.

One CodeSystem per vocabulary: all concepts across every enumeration are
flattened into a single `concept` array. Hierarchy and deprecation are
expressed via `concept.property` entries (`parent`, `status`, `replaced-by`)
rather than nesting, per DESIGN.md.

This script trusts its input; run `validate.py` first.

Usage: python scripts/generate_fhir.py vocabularies/{vocab_id} output/fhir
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

import yaml

from models import Concept, Enumeration, Vocabulary

VOCAB_METADATA_FILENAME = "vocabulary_metadata.yml"
_FHIR_ID_INVALID = re.compile(r"[^A-Za-z0-9\-.]")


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


def _sanitize_fhir_id(value: str) -> str:
    return _FHIR_ID_INVALID.sub("-", value)[:64]


def _concept_entry(concept: Concept) -> dict:
    entry: dict[str, object] = {"code": concept.id, "display": concept.display}
    if concept.description:
        entry["definition"] = concept.description

    if concept.synonyms:
        entry["designation"] = [
            {k: v for k, v in {"value": s.label, "language": s.language}.items() if v is not None}
            for s in concept.synonyms
        ]

    properties = []
    if concept.parent_id:
        properties.append({"code": "parent", "valueCode": concept.parent_id})
    if concept.deprecated:
        properties.append({"code": "status", "valueCode": "retired"})
    if concept.replaced_by:
        properties.append({"code": "replaced-by", "valueCode": concept.replaced_by})
    if properties:
        entry["property"] = properties

    return entry


def build_codesystem(vocab: Vocabulary, enumerations: list[Enumeration]) -> dict:
    concepts = [c for enum in enumerations for c in enum.concepts]
    fhir_system = str(vocab.fhir_system)

    return {
        "resourceType": "CodeSystem",
        "id": _sanitize_fhir_id(vocab.vocabulary_id),
        "url": fhir_system,
        "version": vocab.version,
        "name": vocab.vocabulary_id,
        "title": vocab.name,
        "status": "active",
        "content": "complete",
        "caseSensitive": True,
        "description": vocab.description,
        "count": len(concepts),
        "property": [
            {
                "code": "parent",
                "uri": "http://hl7.org/fhir/concept-properties#parent",
                "description": "The parent concept in the vocabulary's hierarchy",
                "type": "code",
            },
            {
                "code": "status",
                "uri": f"{fhir_system}#status",
                "description": "Concept status; 'retired' marks a deprecated concept",
                "type": "code",
            },
            {
                "code": "replaced-by",
                "uri": f"{fhir_system}#replaced-by",
                "description": "CURIE of the concept that replaces this deprecated concept",
                "type": "code",
            },
        ],
        "concept": [_concept_entry(c) for c in concepts],
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("vocab_dir", type=Path, help="Path to vocabularies/{vocab_id}")
    parser.add_argument("output_dir", type=Path, help="Directory to write the CodeSystem JSON into")
    args = parser.parse_args()

    if not args.vocab_dir.is_dir():
        print(f"error: vocabulary directory not found: {args.vocab_dir}", file=sys.stderr)
        return 1

    vocab = load_vocabulary(args.vocab_dir)
    enumerations = load_enumerations(args.vocab_dir)
    resource = build_codesystem(vocab, enumerations)

    args.output_dir.mkdir(parents=True, exist_ok=True)
    out_path = args.output_dir / f"{vocab.vocabulary_id}.json"
    out_path.write_text(json.dumps(resource, indent=2) + "\n")

    print(f"wrote {out_path} ({len(resource['concept'])} concepts)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
