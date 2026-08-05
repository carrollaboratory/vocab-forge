"""Pydantic models for the vocab-forge controlled vocabulary system.

See DESIGN.md for the full schema. These models cover structural/type validation
only (required fields, CURIE format, `replaced_by` implies `deprecated`); rules
that need cross-file context (ID uniqueness, dangling references, circular
replacement chains) live in validate.py.
"""

from __future__ import annotations

from datetime import date
from typing import Literal

from pydantic import AnyUrl, BaseModel, ConfigDict, Field, model_validator

# OBO-style concept ID: {CURIE_PREFIX}:{zero_padded_7digit_int}, e.g. MYVO:0000001
CURIE_PATTERN = r"^[A-Za-z][A-Za-z0-9]*:\d{7}$"

MappingRelationship = Literal[
    "exact_match",
    "broad_match",
    "narrow_match",
    "related_match",
]


class Synonym(BaseModel):
    """Alternative text label within the vocabulary's own namespace."""

    model_config = ConfigDict(extra="forbid")

    label: str
    language: str | None = None


class Mapping(BaseModel):
    """SKOS-style link from a concept to an external ontology term."""

    model_config = ConfigDict(extra="forbid")

    relationship: MappingRelationship
    curie: str


class Concept(BaseModel):
    """A single controlled-vocabulary term within an enumeration."""

    model_config = ConfigDict(extra="forbid")

    id: str = Field(pattern=CURIE_PATTERN)
    linkml_name: str
    display: str
    description: str | None = None
    parent_id: str | None = Field(default=None, pattern=CURIE_PATTERN)
    relationship: str | None = None
    synonyms: list[Synonym] = Field(default_factory=list)
    mappings: list[Mapping] = Field(default_factory=list)
    deprecated: bool = False
    replaced_by: str | None = Field(default=None, pattern=CURIE_PATTERN)
    # tooling-populated
    created_at: date | None = None
    created_by: str | None = None

    @model_validator(mode="after")
    def _replaced_by_requires_deprecated(self) -> Concept:
        if self.replaced_by is not None and not self.deprecated:
            raise ValueError(
                f"concept {self.id!r} sets replaced_by but is not marked deprecated"
            )
        return self


class Enumeration(BaseModel):
    """One LinkML enum's worth of concepts, plus the enum's own metadata."""

    model_config = ConfigDict(extra="forbid")

    linkml_enum_name: str
    display: str
    description: str | None = None
    default_relationship: str | None = None
    concepts: list[Concept] = Field(default_factory=list)


class Vocabulary(BaseModel):
    """Top-level metadata for a controlled vocabulary (vocabulary_metadata.yml)."""

    model_config = ConfigDict(extra="forbid")

    vocabulary_id: str
    name: str
    description: str
    base_uri: AnyUrl
    curie_prefix: str = Field(pattern=r"^[A-Za-z][A-Za-z0-9]*$")
    fhir_system: AnyUrl
    version: str
