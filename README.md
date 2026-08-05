# vocab-forge

Vocabulary build system for non-standardized terms used with data within our various warehouses.

vocab-forge is a lightweight, Git-native controlled vocabulary system: vocabulary
content lives as YAML files that anyone can edit with a text editor (including the
GitHub web UI), and tooling generates every downstream artifact — a FHIR
CodeSystem, OMOP vocabulary tables, a merged monolith YAML, a data-harmonization
CSV, and a browsable Docsify site. See [DESIGN.md](DESIGN.md) for the full
schema and pipeline design.

## Requirements

- [`uv`](https://github.com/astral-sh/uv) — manages the Python version and dependencies; no separate install step needed, `just` recipes run everything through `uv run`
- [`just`](https://github.com/casey/just) as the command runner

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
