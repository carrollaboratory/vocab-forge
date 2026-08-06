# vocab-forge

Vocabulary build system for non-standardized terms used with data within our various warehouses.

vocab-forge is a lightweight, Git-native controlled vocabulary system: vocabulary
content lives as YAML files that anyone can edit with a text editor (including the
GitHub web UI), and tooling generates every downstream artifact — a FHIR
CodeSystem, OMOP vocabulary tables, a merged monolith YAML, a data-harmonization
CSV, and a browsable Docsify site. See [DESIGN.md](DESIGN.md) for the full
schema and pipeline design.

## Release Flow

![Release Flow Diagram](img/vocab_forge_author_flow_v4.png)

## Vocabulary Import

![Vocabulary Import](img/vocab_forge_linkml_import_flow_v3.svg)

## Requirements

- [`uv`](https://github.com/astral-sh/uv) — manages the Python version and dependencies; no separate install step needed, `just` recipes run everything through `uv run`
- [`just`](https://github.com/casey/just) as the command runner

## Local Setup

While you do not need to install locally just to add or edit vocubulary information, it is required for importing and updating content to and from a linkml model. Please note, any model interaction assumes the model has been cloned to your local machine. 

To get everything setup to run locally (typcally only required for the first time):
```bash
just install
``` 

Then, simply run the build:
```bash
just build
```

If you want to view the vocabulary terms in the browser:
```bash
just testdoc
```




## Just recipes

| Recipe | What it does |
|---|---|
| `just install` | Set up the local dev environment: creates `.venv`, installs locked dependencies |
| `just` / `just build` | Validate and generate artifacts for every vocabulary in `vocabs` |
| `just build-vocab {vocab}` | Validate and generate artifacts for one vocabulary |
| `just validate-all` | Validate every vocabulary, generating nothing (used by CI to fail fast) |
| `just generate-all` | Generate artifacts for every vocabulary (assumes `validate-all` already passed) |
| `just validate {vocab}` | Validate one vocabulary against `scripts/validate.py`'s rules |
| `just generate {vocab}` | Generate FHIR, OMOP, monolith, harmony CSV, and docs output for one vocabulary |
| `just import-linkml {schema} {vocab}` | Bootstrap a vocabulary directory from a local LinkML schema |
| `just patch-linkml {schema} {vocab}` | Rewrite a LinkML schema's permissible values to use OBO CURIEs |
| `just gendoc` | Regenerate `docs/` for every vocabulary, without touching FHIR/OMOP/monolith output |
| `just testdoc` | Serve `docs/` locally at `http://localhost:8000` so you can preview it in a browser |

Artifacts are written to `output/` (gitignored, CI-only) and `docs/` (gitignored;
published to GitHub Pages by CI, never committed). Adding a second vocabulary
just means appending its ID to the `vocabs` variable in the `justfile`.

## Creating a New Enumeration by Hand

You don't need a LinkML schema to add a new branch of terms — despite the name,
an "enumeration" here is just one YAML file grouping a set of related concepts
under `vocabularies/{vocab_id}/`. To create one:

1. Copy the blank template below into `vocabularies/{vocab_id}/{YourEnumName}.yml`
2. Fill in every field marked `REQUIRED`; leave `optional` fields blank or delete them
3. Duplicate the `concepts:` entry for each additional term
4. Run `just validate {vocab_id}` to confirm it's well-formed

```yaml
# --- Enumeration metadata ---
linkml_enum_name: YourEnumName       # REQUIRED -- also becomes the filename stem
display: Your Enum Display Name      # REQUIRED -- human-readable label
description:                         # optional
default_relationship:                # optional -- applied to concepts that omit `relationship`, e.g. is_a

# --- Concepts ---
concepts:
  - id: MYVO:0000000                 # REQUIRED -- see "On id values" below
    linkml_name: your_term_slug      # REQUIRED -- a stable snake_case identifier, unique within this file
    display: Your Term Display Name  # REQUIRED -- human-readable label
    description:                     # optional
    parent_id: null                  # optional -- CURIE of a parent concept, or null
    relationship:                    # optional -- overrides default_relationship above
    synonyms: []                     # optional -- see "Synonyms vs. Mappings" in DESIGN.md
    mappings: []                     # optional -- see "Synonyms vs. Mappings" in DESIGN.md
    deprecated: false                # optional -- defaults to false
    replaced_by: null                # optional -- only meaningful if deprecated: true
    created_at:                      # optional -- e.g. 2026-08-05
    created_by:                      # optional -- your GitHub username
```

**On `id` values:** these are normally auto-assigned by `import_linkml.py`,
but there's no equivalent helper for hand-authored entries. Pick the next
unused number for your vocabulary's `curie_prefix` — check the highest `id`
across `vocabularies/{vocab_id}/*.yml` and increment it, zero-padded to 7
digits (e.g. `MYVO:0000042`). Once committed, an id is permanent: never reuse
or renumber one, even if the concept is later deprecated.
