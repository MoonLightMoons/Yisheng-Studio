"""Bounded Agent options and immutable memory packets."""

import hashlib
import json
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator


def packet_digest(value):
    return hashlib.sha256(
        json.dumps(
            value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False
        ).encode()
    ).hexdigest()


class AgentOptions(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)
    max_review_rounds: int = Field(default=2, ge=1, le=5)
    max_requests: int = Field(default=64, ge=3, le=200)
    max_memory_items: int = Field(default=100, ge=0, le=500)
    max_retrieval_characters: int = Field(default=12000, ge=0, le=60000)
    max_tool_steps: int = Field(default=2, ge=0, le=64, json_schema_extra={"creation_default": 8})


class MemoryEvidence(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    source_id: str = Field(min_length=1, max_length=128)
    segment_id: str = Field(min_length=1, max_length=128)
    quote: str = Field(min_length=1, max_length=2000)


class MemoryItem(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    kind: Literal["term", "character", "relationship", "plot"]
    key: str = Field(min_length=1, max_length=200)
    value: str = Field(min_length=1, max_length=2000)
    evidence: list[MemoryEvidence] = Field(min_length=1, max_length=20)


class AgentMemory(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    version: Literal["1"] = "1"
    id: str = Field(pattern=r"^mem_[0-9a-f]{64}$")
    digest: str = Field(pattern=r"^[0-9a-f]{64}$")
    parent_digest: str | None = Field(default=None, pattern=r"^[0-9a-f]{64}$")
    items: list[MemoryItem] = Field(default_factory=list, max_length=500)

    @model_validator(mode="after")
    def valid_digest(self):
        expected = packet_digest(self.model_dump(mode="json", exclude={"id", "digest"}))
        if self.digest != expected or self.id != f"mem_{expected}":
            raise ValueError("记忆摘要无效")
        return self


def new_memory(items, parent_digest=None):
    body = {
        "version": "1",
        "parent_digest": parent_digest,
        "items": [MemoryItem.model_validate(item).model_dump(mode="json") for item in items],
    }
    digest = packet_digest(body)
    return AgentMemory.model_validate({**body, "id": f"mem_{digest}", "digest": digest}).model_dump(
        mode="json"
    )
