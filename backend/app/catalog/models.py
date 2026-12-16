"""Pydantic models for catalog terms, as drafted by the LLM and as stored after approval."""

import hashlib
import json
from typing import Literal, Optional

from pydantic import BaseModel, Field, model_validator

Status = Literal["draft", "approved", "rejected"]
CONTENT_FIELDS = ("name", "synonyms", "description", "table", "column", "sql_expression", "is_ambiguous", "readings")


class Reading(BaseModel):
    """One possible meaning of an ambiguous term."""
    id: str = Field(min_length=1, max_length=64, pattern=r"^[a-z0-9_]+$")
    label: str = Field(min_length=1, max_length=120)
    definition: str = Field(min_length=1, max_length=400)
    sql_expression: str = Field(min_length=1, max_length=1000)


class DraftTerm(BaseModel):
    name: str = Field(min_length=1, max_length=80)
    synonyms: list[str] = Field(default_factory=list, max_length=15)
    description: str = Field(min_length=1, max_length=600)
    table: str = Field(min_length=1, max_length=64)
    column: Optional[str] = Field(default=None, max_length=64)
    sql_expression: str = Field(default="", max_length=1000)
    is_ambiguous: bool = False
    readings: list[Reading] = Field(default_factory=list, max_length=5)

    @model_validator(mode="after")
    def _consistent(self) -> "DraftTerm":
        if self.is_ambiguous and len(self.readings) < 2:
            raise ValueError(f"{self.name}: an ambiguous term needs at least 2 readings")
        if not self.is_ambiguous and not self.sql_expression:
            raise ValueError(f"{self.name}: a non-ambiguous term needs a sql_expression")
        return self


class DraftOutput(BaseModel):
    """What the LLM must return."""
    terms: list[DraftTerm] = Field(min_length=1, max_length=60)


class CatalogEntry(DraftTerm):
    """A term in the YAML file: the drafted content plus review state."""
    status: Status = "draft"
    source: Literal["auto", "manual"] = "auto"
    drafted_hash: Optional[str] = None  # hash of the content as drafted; a different hash means a person edited it

    def content(self) -> dict:
        return self.model_dump(include=set(CONTENT_FIELDS))

    def content_hash(self) -> str:
        return content_hash(self.content())

    @property
    def key(self) -> str:
        return term_key(self.name)

    @property
    def edited(self) -> bool:
        return self.drafted_hash is not None and self.drafted_hash != self.content_hash()


def term_key(name: str) -> str:
    return " ".join(name.lower().replace("_", " ").split())


def content_hash(content: dict) -> str:
    return hashlib.sha256(json.dumps(content, sort_keys=True, default=str).encode()).hexdigest()[:16]


def embedding_text(e: DraftTerm) -> str:
    """What gets embedded for search by meaning: name + synonyms + description."""
    syn = f" Also called: {', '.join(e.synonyms)}." if e.synonyms else ""
    return f"{e.name.replace('_', ' ')}.{syn} {e.description}"
