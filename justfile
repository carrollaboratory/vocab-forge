# Add vocab IDs here as vocabularies are added
vocabs := "CAM"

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
testdoc: gendoc
    uv run python -m http.server 8080 --directory docs
