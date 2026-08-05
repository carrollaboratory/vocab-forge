# vocab-forge - Vocabulary Management System — Design Document

A lightweight, Git-native controlled vocabulary system that stores definitions as
YAML files and generates FHIR CodeSystem, OMOP, and documentation artifacts.

---

## Goals

- Vocabulary content lives in Git and is editable with any text editor (including the GitHub web UI)
- Tooling generates all downstream artifacts; humans only manage YAML source files
- Replaces ad-hoc LinkML enumeration values with stable, CURIE-addressed concepts that can be treated like any other ontology term
- Supports FHIR CodeSystem and OMOP as primary artifact targets
- Docsify site provides a human-friendly browseable view

---

## Repository Layout

```
vocabularies/
  {vocab_id}/
    vocabulary_metadata.yml
    {linkml_enum_name}.yml      # one file per enum; all concepts inside
    {another_enum_name}.yml

scripts/
  models.py                    # Pydantic models (build first)
  validate.py
  import_linkml.py             # bootstrap from a local LinkML schema
  patch_linkml.py              # rewrite LinkML schema to use OBO CURIEs
  generate_fhir.py
  generate_omop.py
  generate_monolith.py         # merged single YAML per vocabulary
  generate_harmony.py          # old-linkml-code -> new-CURIE mapping CSV
  generate_docs.py             # Docsify markdown → docs/
  detect_version_bump.py       # used by CI to decide whether a push should publish

docs/                          # Docsify site; generated fresh and deployed to
                                # GitHub Pages by CI, never committed to git
output/                        # generated artifacts (gitignored, CI-only)
  fhir/
  omop/

justfile
pyproject.toml                 # dependencies; managed by uv, no separate install step
uv.lock
.github/
  workflows/
    build.yml                  # push to main: validate, then publish on a version bump
    pr-validate.yml             # pull requests targeting main: validate only
```

---

## Vocabulary Metadata

**`vocabularies/{vocab_id}/vocabulary_metadata.yml`**

```yaml
vocabulary_id: myvo
name: My Vocabulary
description: Core controlled vocabulary for the lab
base_uri: https://example.org/vocab/myvo/
curie_prefix: MYVO
fhir_system: https://example.org/fhir/CodeSystem/myvo
version: "0.1.0"
```

---

## Enumeration File

One file per LinkML enum. Filename mirrors `linkml_enum_name`. Contains enumeration
metadata and a flat list of all concepts — no sub-grouping for now.

**`vocabularies/{vocab_id}/{linkml_enum_name}.yml`**

```yaml
# --- Enumeration metadata ---
linkml_enum_name: BloodTypeEnum       # stashed original LinkML name; also the filename stem
display: Blood Types
description: ABO and Rh blood type classification
default_relationship: is_a            # optional; applied to concepts that omit relationship

# --- Concepts ---
concepts:
  - id: MYVO:0000001
    linkml_name: blood_type_a_positive    # original permissible_value key, preserved here
    display: Blood Type A+
    description: Type A with positive Rh factor
    parent_id: null                       # CURIE of parent concept; null = root
    relationship: is_a                    # optional; overrides enum default_relationship
    synonyms:
      - label: "A Positive"
        language: en                      # optional
    mappings:
      - relationship: exact_match         # SKOS: exact_match | broad_match | narrow_match | related_match
        curie: SNOMED:278147001
    deprecated: false
    replaced_by: null                     # CURIE of replacement concept if deprecated
    # tooling-populated:
    created_at: 2024-01-15
    created_by: github_username

  - id: MYVO:0000002
    linkml_name: blood_type_a_negative
    display: Blood Type A-
    deprecated: true
    replaced_by: MYVO:0000001
```

---

## Concept Identity

| Field | Role |
|---|---|
| `id` | Canonical stable identifier; forms the CURIE; never changes after assignment |
| `linkml_name` | Original LinkML permissible value key; preserved for traceability |
| `display` | Human-readable label used in all artifacts |

### ID Format

OBO-style: `{CURIE_PREFIX}:{zero_padded_7digit_int}` — e.g., `MYVO:0000001`.

IDs are **auto-assigned at import time** and written into the YAML. Assignment scans
all existing YAML files across the vocabulary for the current maximum integer, then
increments. No external registry file. Once written, IDs are permanent — deprecated
concepts retain their ID forever.

---

## Hierarchy

- Single parent per concept only (`parent_id` is a CURIE or null)
- Declared explicitly on the concept; folder layout carries no semantic meaning
- `default_relationship` on the enumeration applies to all concepts that omit `relationship`
- Hierarchy is shallow by design — this is a stopgap, not a formal ontology

---

## Synonyms vs. Mappings

These are intentionally kept separate:

**Synonyms** — alternative text labels within your own vocabulary:
```yaml
synonyms:
  - label: "A Positive"
    language: en
```

**Mappings** — links to external concepts using SKOS relationships:
```yaml
mappings:
  - relationship: exact_match
    curie: SNOMED:278147001
```

---

## Deprecation and Replacement

- `deprecated: true` + `replaced_by: {CURIE}` marks a concept as retired
- `replaced_by` may point to a concept that is itself deprecated (chains are supported)
- Artifact generators resolve the chain to the terminal non-deprecated concept for
  mapping purposes, but preserve the direct `replaced_by` link in records
- Circular replacement chains are a hard validation error
- Chains longer than one hop emit a warning

---

## LinkML Import Script (`import_linkml.py`)

Bootstraps a vocabulary directory from a local LinkML schema file.

Enums are collected from the given schema file plus every schema it locally
imports, recursively, following LinkML's `imports:` list (a common pattern is
one enum per file, all imported into a top-level schema). A plain import name
like `EnumFoo` resolves to `EnumFoo.yaml`/`.yml` next to the importing file;
CURIE-style imports like `linkml:types` refer to a standard/remote schema, not
a local file, and are silently skipped. Anything else that fails to resolve is
flagged in the summary report as a likely path/naming mismatch.

### First Run: Scaffolding `vocabulary_metadata.yml`

If `vocab_dir` has no `vocabulary_metadata.yml` yet, the script creates one
with placeholder values instead of importing anything, then stops. `vocabulary_id`
is filled in from the directory name and `curie_prefix` gets a guessed
uppercase default; everything else that can't be guessed (`name`, `description`,
`base_uri`, `fhir_system`) is left as a literal `TODO` with an inline comment
explaining what's expected. The console output lists exactly which fields need
attention. Re-running before those are filled in fails with a clean,
field-by-field validation error rather than importing against garbage values.

### Enum Classification

| Condition | Behavior |
|---|---|
| All permissible values have `meaning` | **Skip** — already externally coded; noted in summary |
| No permissible values have `meaning` | **Import** — auto-assign OBO IDs |
| Mixed (some have `meaning`, some don't) | **Skip with loud warning** — flagged for manual review |

### Field Mapping

| LinkML | Vocabulary |
|---|---|
| `enum.name` | `linkml_enum_name`; used as filename stem |
| `enum.description` | enumeration `description` |
| `permissible_value` key | concept `linkml_name`; used as `display` if no title |
| `permissible_value.title` | concept `display` |
| `permissible_value.description` | concept `description` |
| `permissible_value.meaning` | `mappings[0].curie` with `exact_match` (if present) |
| *(auto-generated)* | concept `id` |

### Summary Report Buckets

- ✅ **Imported** — no meanings; OBO IDs assigned
- ⏭️ **Skipped (external)** — all values have `meaning`; will be handled manually
- ⚠️ **Skipped (mixed)** — needs manual review before import

The script is idempotent: re-running skips enums whose YAML file already exists.

---

## LinkML Patch Script (`patch_linkml.py`)

Rewrites the source LinkML schema to replace permissible value keys with OBO CURIEs
after a successful import. Run this after `import_linkml.py` as a coordinated cut-over.

Like `import_linkml.py`, enums are located across the given schema file plus
every schema it locally imports, recursively. Each patched enum is written
back to whichever file actually defines it — not necessarily the top-level
schema file — so a schema split into one file per enum (a common LinkML
pattern) stays split, and only files that actually changed get touched.

**Before:**
```yaml
enums:
  BloodTypeEnum:
    permissible_values:
      blood_type_a_positive:
        description: Type A with positive Rh factor
```

**After:**
```yaml
enums:
  BloodTypeEnum:
    permissible_values:
      MYVO:0000001:
        title: Blood Type A+
        description: Type A with positive Rh factor
        meaning: MYVO:0000001
        aliases:
          - blood_type_a_positive
```

⚠️ This is a **breaking change** for any data using the old string values. The script
emits a migration report — renamed values, permissible values with no matching
concept (left as-is), and conflicts (see below). Coordinate with downstream
consumers before running.

### Already-externally-coded conflicts

A permissible value that matches one of our concepts by `linkml_name` is left
untouched rather than rewritten if it already looks externally coded: its
original key is itself CURIE-shaped (e.g. `DUO:00000044`), or it already
carries a `meaning`. Some LinkML enums mix genuinely-local permissible values
with ones that were already assigned a real external CURIE at authoring time,
without that being signaled by a `meaning` field at import time — so
`import_linkml.py`'s classification (which only checks for `meaning`) can
still import one and assign it a vocab-forge id. `patch_linkml.py` catches
this at the coordinated cut-over point instead of clobbering a real external
identifier: the conflicting value is left alone and reported, so someone can
manually remove that concept from the vocabulary if it shouldn't have been
imported.

---

## Validation Rules

| Rule | Severity |
|---|---|
| Required fields present (`id`, `display` on concepts; `vocabulary_id`, `curie_prefix`, `fhir_system` on metadata) | Error |
| All concept `id` values match `{curie_prefix}:\d{7}` | Error |
| All `id` values unique within vocabulary | Error |
| All `parent_id` and `replaced_by` CURIEs reference existing concept IDs | Error |
| Circular replacement chains | Error |
| `replaced_by` set but `deprecated: false` | Error |
| External mapping CURIEs are syntactically valid | Warning |
| Replacement chains longer than one hop | Warning |

---

## Artifact Outputs

### FHIR CodeSystem

- One CodeSystem resource per vocabulary
- `url` = `fhir_system` from vocabulary metadata
- Concepts become `concept` entries
- Hierarchy expressed via `concept.property` with `parent` codes
- Deprecated concepts included with `status = retired` and `replaced-by` property

### OMOP

Five CSV files per vocabulary:

| File | Notes |
|---|---|
| `VOCABULARY.csv` | One row per vocabulary |
| `CONCEPT.csv` | One row per concept; integer `concept_id` derived from OBO suffix (e.g., `MYVO:0000042` → `42`, optionally with a configured base offset) |
| `CONCEPT_RELATIONSHIP.csv` | Hierarchy + `replaced_by` only |
| `CONCEPT_SYNONYM.csv` | One row per synonym |
| `CONCEPT_ANCESTOR.csv` | Transitive closure of hierarchy (single-parent assumption) |

Deprecated concepts appear in `CONCEPT` with `invalid_reason = 'D'` and a
`Concept replaced by` row in `CONCEPT_RELATIONSHIP`.

External mappings (`concept.mappings`) are **not** written to
`CONCEPT_RELATIONSHIP.csv`. This vocabulary's OMOP output is only ever used as
an ingest format into our own warehouse tooling — it never sits alongside the
real external vocabularies (SNOMED, ICD10, ...) in the same OMOP install, so
there's no real `concept_id` to map to. SKOS mappings remain available in the
source YAML and other artifacts (FHIR, monolith).

### Monolith YAML

Merged single YAML file containing vocabulary metadata and all enumerations.
Useful for sharing or downstream consumption without directory traversal.

### Harmony CSV

`{vocabulary_id}_harmony.csv` — a true comma-delimited CSV (unlike the OMOP
output) mapping each concept's original LinkML permissible value name to its
new vocab-forge CURIE, for downstream data harmonization/migration. One row
per concept, across every enumeration:

| Column | Source |
|---|---|
| `local_code` | `linkml_name` |
| `text` | `display` |
| `table_name` | the enum's `linkml_enum_name` |
| `parent_varname` | *(always blank)* |
| `local_code_system` | the enum's `linkml_enum_name` |
| `code` | `id` |
| `display` | `display` |
| `code_system` | vocabulary metadata's `fhir_system` |
| `comment` | *(always blank)* |

### Docsify Site

- One `.md` per enumeration, rendered to `docs/`
- Auto-generated sidebar index, merged per-vocabulary via marker-delimited
  blocks so multiple vocabularies can share one site without clobbering each
  other's entries
- `docs/` is fully generated and never committed to git; CI deploys it
  straight to GitHub Pages via the Pages deployment API
  (`actions/upload-pages-artifact` + `actions/deploy-pages`), only when a
  publish is triggered (see GitHub Actions)

---

## Justfile

```justfile
# Add vocab IDs here as vocabularies are added
vocabs := "myvo"

default: build

# Set up the local dev environment: creates .venv and installs locked dependencies.
install:
    uv sync

build:
    for vocab in {{vocabs}}; do just build-vocab $vocab; done

build-vocab vocab:
    just validate {{vocab}}
    just generate {{vocab}}

# Validate every vocabulary before generating anything (used by CI to fail fast).
validate-all:
    for vocab in {{vocabs}}; do just validate $vocab; done

# Generate artifacts for every vocabulary (assumes validate-all already passed).
generate-all:
    for vocab in {{vocabs}}; do just generate $vocab; done

validate vocab:
    uv run python scripts/validate.py vocabularies/{{vocab}}

generate vocab:
    uv run python scripts/generate_fhir.py vocabularies/{{vocab}} output/fhir
    uv run python scripts/generate_omop.py vocabularies/{{vocab}} output/omop
    uv run python scripts/generate_monolith.py vocabularies/{{vocab}} output/{{vocab}}_monolith.yml
    uv run python scripts/generate_harmony.py vocabularies/{{vocab}} output
    uv run python scripts/generate_docs.py vocabularies/{{vocab}} docs

import-linkml schema vocab:
    uv run python scripts/import_linkml.py {{schema}} vocabularies/{{vocab}}

patch-linkml schema vocab:
    uv run python scripts/patch_linkml.py {{schema}} vocabularies/{{vocab}}

# Regenerate docs/ for every vocabulary, without touching FHIR/OMOP/monolith output.
gendoc:
    for vocab in {{vocabs}}; do uv run python scripts/generate_docs.py vocabularies/$vocab docs; done

# Serve docs/ locally so you can preview it in a browser (Docsify needs http://, not file://).
testdoc:
    uv run python -m http.server 8000 --directory docs
```

Adding a second vocabulary: append its ID to the `vocabs` variable.

---

## GitHub Actions

Two workflows: `pr-validate.yml` runs `just validate-all` on every pull
request targeting `main`, so validation errors surface during review instead
of after merge. `build.yml` runs on push to `main` — which a merged PR
produces the same as a direct push, so no separate "on merge" trigger is
needed — and does the following:

1. `just validate-all` — always runs, a fast fail-fast gate on every commit.
2. `scripts/detect_version_bump.py` compares each vocabulary's
   `vocabulary_metadata.yml` against the previous commit. If no `version`
   field changed anywhere, the run stops here — validate-only, nothing
   published.
3. If a version changed: `just generate-all` runs first (before any tag or
   release is created, so a generation failure never leaves a dangling tag or
   an empty release). Then, for each bumped vocabulary, a tag
   (`{vocab_id}-v{version}`) and a GitHub Release are created. The FHIR JSON,
   monolith YAML, and harmony CSV are attached individually; the five OMOP
   CSVs are zipped flat (no directory nesting) into `OMOP-{vocabulary_id}-{version}.zip`
   before being attached, matching how OHDSI's own Athena vocabulary bundles
   are distributed.
4. `docs/` is deployed to GitHub Pages via the Pages deployment API
   (`actions/upload-pages-artifact` + `actions/deploy-pages`) — never
   committed to git.

Publishing is scoped to a `version` bump rather than every push: it keeps the
YAML source authoritative for what "published" means, without relying on
someone remembering to tag a release separately.

---

## Implementation Order

1. **`models.py`** — Pydantic models for `Vocabulary`, `Enumeration`, `Concept`, `Synonym`, `Mapping`. Everything depends on this.
2. **`validate.py`** — safety net before anything writes files
3. **`import_linkml.py`** — exercises models against real data immediately
4. **`patch_linkml.py`** — depends on stable import
5. **`generate_fhir.py`** — straightforward once models are solid
6. **`generate_omop.py`** — most complex; `CONCEPT_ANCESTOR` transitive closure last
7. **`generate_monolith.py`** — trivial at this point
8. **`generate_docs.py`** — outputs to `docs/`
9. **`justfile` + GitHub Actions** — wire everything together

---

## Assumptions and Constraints

- Single parent per concept (no multiple inheritance)
- Hierarchy is shallow and non-rigorous; not intended as a formal ontology
- Lifecycle management (deprecation, deletion) is the responsibility of file editors, not tooling
- Deleting a YAML file or a concept entry within one is a valid and accepted operation
- Only a single vocabulary is in scope initially; multi-vocab supported structurally from day one
- Python is the implementation language for all scripts
