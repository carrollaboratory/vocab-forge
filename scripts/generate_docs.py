#!/usr/bin/env python3
"""Generate a Docsify site page set for a vocabulary.

Writes one .md page per enumeration under docs/{vocab_id}/, plus a vocab
overview page, and merges an auto-generated sidebar block for this vocab into
the shared docs/_sidebar.md. The site shell (index.html, root README.md,
.nojekyll) is written every run too — everything under docs/ is generated,
never hand-edited, matching the project's "humans only manage YAML" model.

Since `just build` loops generate_docs.py once per vocabulary into the same
shared docs/ directory, per-vocab content is namespaced under docs/{vocab_id}/
and the sidebar is updated via a marker-delimited block per vocab, so runs for
different vocabularies don't clobber each other. Stale enum pages left behind
by a deleted enum YAML file are removed on each run for the current vocab.

This script trusts its input; run validate.py first.

Usage: python scripts/generate_docs.py vocabularies/{vocab_id} docs
"""

from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

import yaml

from models import Concept, Enumeration, Vocabulary

VOCAB_METADATA_FILENAME = "vocabulary_metadata.yml"

INDEX_HTML = """<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8">
  <title>Vocab Forge</title>
  <meta http-equiv="X-UA-Compatible" content="IE=edge,chrome=1">
  <meta name="viewport" content="width=device-width,initial-scale=1,user-scalable=no">
  <link rel="stylesheet" href="//cdn.jsdelivr.net/npm/docsify@4/lib/themes/vue.css">
</head>
<body>
  <div id="app"></div>
  <script>
    window.$docsify = {
      name: 'Vocab Forge',
      loadSidebar: true,
      subMaxLevel: 2,
      auto2top: true,
    }
  </script>
  <script src="//cdn.jsdelivr.net/npm/docsify@4"></script>
</body>
</html>
"""

ROOT_README = """# Vocab Forge

Browse the vocabularies in the sidebar.
"""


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


def _escape_md_cell(text: str) -> str:
    return text.replace("|", "\\|").replace("\n", " ")


def _status_note(concept: Concept) -> str:
    if concept.deprecated:
        if concept.replaced_by:
            return f"Deprecated \u2192 replaced by `{concept.replaced_by}`"
        return "Deprecated"
    return "Active"


def _parent_note(concept: Concept, by_id: dict[str, Concept]) -> str:
    if not concept.parent_id:
        return "\u2014"
    parent = by_id.get(concept.parent_id)
    if parent is None:
        return f"`{concept.parent_id}`"
    return f"{parent.display} (`{parent.id}`)"


def render_enum_page(enum: Enumeration, by_id: dict[str, Concept]) -> str:
    lines = [f"# {enum.display}", ""]
    if enum.description:
        lines += [enum.description, ""]

    lines += ["| CURIE | Display | Parent | Status |", "|---|---|---|---|"]
    for c in enum.concepts:
        lines.append(
            f"| `{c.id}` | {_escape_md_cell(c.display)} | "
            f"{_escape_md_cell(_parent_note(c, by_id))} | {_status_note(c)} |"
        )
    lines += ["", "---", ""]

    for c in enum.concepts:
        lines.append(f"### {c.display} \u2014 `{c.id}`")
        lines.append("")
        if c.description:
            lines.append(c.description)
            lines.append("")

        details = [f"- **linkml_name:** `{c.linkml_name}`"]
        if c.parent_id:
            details.append(f"- **Parent:** {_parent_note(c, by_id)}")
        details.append(f"- **Status:** {_status_note(c)}")
        if c.synonyms:
            syn_text = ", ".join(f"{s.label} ({s.language})" if s.language else s.label for s in c.synonyms)
            details.append(f"- **Synonyms:** {syn_text}")
        if c.mappings:
            map_text = ", ".join(f"`{m.curie}` ({m.relationship})" for m in c.mappings)
            details.append(f"- **Mappings:** {map_text}")
        if c.created_at:
            created = f"- **Created:** {c.created_at.isoformat()}"
            if c.created_by:
                created += f" by {c.created_by}"
            details.append(created)

        lines += details
        lines.append("")

    return "\n".join(lines)


def render_vocab_readme(vocab: Vocabulary, enumerations: list[Enumeration]) -> str:
    lines = [
        f"# {vocab.name}",
        "",
        vocab.description,
        "",
        f"- **Vocabulary ID:** `{vocab.vocabulary_id}`",
        f"- **CURIE prefix:** `{vocab.curie_prefix}`",
        f"- **Version:** {vocab.version}",
        f"- **Base URI:** {vocab.base_uri}",
        f"- **FHIR CodeSystem:** {vocab.fhir_system}",
        "",
        "## Enumerations",
        "",
    ]
    for enum in enumerations:
        # Docsify's relative-link resolution from a folder's README.md doesn't
        # reliably prepend the folder itself, so link paths must be prefixed
        # with vocabulary_id explicitly rather than left bare (would land on
        # /#/{enum} instead of /#/{vocabulary_id}/{enum}).
        lines.append(
            f"- [{enum.display}]({vocab.vocabulary_id}/{enum.linkml_enum_name}.md) ({len(enum.concepts)} concepts)"
        )
    lines.append("")
    return "\n".join(lines)


def render_sidebar_block(vocab: Vocabulary, enumerations: list[Enumeration]) -> str:
    lines = [f"- **{vocab.name}**", f"  - [Overview]({vocab.vocabulary_id}/README.md)"]
    for enum in enumerations:
        lines.append(f"  - [{enum.display}]({vocab.vocabulary_id}/{enum.linkml_enum_name}.md)")
    return "\n".join(lines)


def update_sidebar(docs_dir: Path, vocab_id: str, block_content: str) -> None:
    sidebar_path = docs_dir / "_sidebar.md"
    existing = sidebar_path.read_text() if sidebar_path.exists() else ""

    start_marker = f"<!-- vocab-forge:{vocab_id}:start -->"
    end_marker = f"<!-- vocab-forge:{vocab_id}:end -->"
    new_block = f"{start_marker}\n{block_content}\n{end_marker}"

    pattern = re.compile(re.escape(start_marker) + r".*?" + re.escape(end_marker), re.DOTALL)
    if pattern.search(existing):
        updated = pattern.sub(new_block, existing)
    elif existing.strip():
        updated = f"{existing.rstrip()}\n\n{new_block}\n"
    else:
        updated = f"{new_block}\n"

    sidebar_path.write_text(updated)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("vocab_dir", type=Path, help="Path to vocabularies/{vocab_id}")
    parser.add_argument("docs_dir", type=Path, help="Docsify site root (shared across vocabularies)")
    args = parser.parse_args()

    if not args.vocab_dir.is_dir():
        print(f"error: vocabulary directory not found: {args.vocab_dir}", file=sys.stderr)
        return 1

    vocab = load_vocabulary(args.vocab_dir)
    if not vocab.vocabulary_id or vocab.vocabulary_id in (".", "..") or "/" in vocab.vocabulary_id or "\\" in vocab.vocabulary_id:
        print(f"error: unsafe vocabulary_id {vocab.vocabulary_id!r}", file=sys.stderr)
        return 1

    enumerations = load_enumerations(args.vocab_dir)
    by_id = {c.id: c for enum in enumerations for c in enum.concepts}

    vocab_docs_dir = args.docs_dir / vocab.vocabulary_id
    vocab_docs_dir.mkdir(parents=True, exist_ok=True)

    current_filenames = {"README.md"} | {f"{enum.linkml_enum_name}.md" for enum in enumerations}
    for existing_page in vocab_docs_dir.glob("*.md"):
        if existing_page.name not in current_filenames:
            existing_page.unlink()

    (vocab_docs_dir / "README.md").write_text(render_vocab_readme(vocab, enumerations))
    for enum in enumerations:
        (vocab_docs_dir / f"{enum.linkml_enum_name}.md").write_text(render_enum_page(enum, by_id))

    args.docs_dir.mkdir(parents=True, exist_ok=True)
    (args.docs_dir / "index.html").write_text(INDEX_HTML)
    (args.docs_dir / "README.md").write_text(ROOT_README)
    (args.docs_dir / ".nojekyll").touch()
    update_sidebar(args.docs_dir, vocab.vocabulary_id, render_sidebar_block(vocab, enumerations))

    n_concepts = sum(len(e.concepts) for e in enumerations)
    print(f"wrote docs for {len(enumerations)} enumeration(s), {n_concepts} concept(s) to {vocab_docs_dir}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
