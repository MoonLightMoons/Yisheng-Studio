"""Immutable, evidence-backed knowledge shared only through explicit branches."""

import json
from datetime import datetime, timezone
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from .agent_translation import MemoryEvidence, packet_digest

MAX_KNOWLEDGE_ITEMS = 2000
MAX_KNOWLEDGE_BYTES = 4 * 1024 * 1024


def validate_knowledge_limits(items):
    if (
        len(items) > MAX_KNOWLEDGE_ITEMS
        or len(json.dumps(items, ensure_ascii=False, sort_keys=True).encode("utf-8"))
        > MAX_KNOWLEDGE_BYTES
    ):
        raise ValueError("知识条目超出数量或字节限制")
    return items


class KnowledgeProposal(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    kind: Literal["term", "character", "relationship", "plot"]
    key: str = Field(min_length=1, max_length=200)
    value: str = Field(min_length=1, max_length=2000)
    certainty: Literal["explicit", "inferred"] = "inferred"
    evidence: list[MemoryEvidence] = Field(min_length=1, max_length=20)
    supersedes: list[str] = Field(default_factory=list, max_length=100)


class KnowledgeItem(KnowledgeProposal):
    id: str = Field(pattern=r"^kbi_[0-9a-f]{64}$")
    visibility_sequence: int = Field(ge=1)

    @model_validator(mode="after")
    def valid_id(self):
        body = self.model_dump(mode="json", exclude={"id", "visibility_sequence"})
        if self.id != "kbi_" + packet_digest(body):
            raise ValueError("知识条目标识无效")
        return self


def visible_items(items, sequence):
    return [i for i in items if i["visibility_sequence"] <= sequence]


def knowledge_metadata(item, items):
    """Derive conflicts only among the caller's explicitly visible facts."""
    visible_ids = {other["id"] for other in items}
    superseded_by = [other["id"] for other in items if item["id"] in other["supersedes"]]
    inactive = {target for other in items for target in other["supersedes"]}
    conflicts = (
        []
        if item["id"] in inactive
        else [
            other["id"]
            for other in items
            if other["id"] != item["id"]
            and other["id"] not in inactive
            and (other["kind"], other["key"]) == (item["kind"], item["key"])
            and other["value"] != item["value"]
        ]
    )
    return {
        "conflicts": conflicts,
        "superseded_by": superseded_by,
        "supersedes": [target for target in item["supersedes"] if target in visible_ids],
    }


def knowledge_conflicts(item, items):
    return knowledge_metadata(item, items)["conflicts"]


def propose_items(existing, proposals, sources, group_audio_ids, visibility_sequence):
    result = [KnowledgeItem.model_validate(i).model_dump(mode="json") for i in existing]
    order = {audio_id: index + 1 for index, audio_id in enumerate(group_audio_ids)}
    for raw in proposals:
        proposal = KnowledgeProposal.model_validate(raw)
        body = proposal.model_dump(mode="json")
        sequences = []
        for evidence in proposal.evidence:
            sequence = order.get(evidence.source_id)
            if (
                sequence is None
                or sequence > visibility_sequence
                or evidence.quote
                not in sources.get(evidence.source_id, {}).get(evidence.segment_id, "")
            ):
                raise ValueError("知识提案引用了未知、未来或不匹配的来源")
            sequences.append(sequence)
        for item_id in proposal.supersedes:
            previous = next((i for i in result if i["id"] == item_id), None)
            if (
                previous is None
                or previous["visibility_sequence"] > visibility_sequence
                or (previous["kind"], previous["key"]) != (proposal.kind, proposal.key)
            ):
                raise ValueError("知识修订只能指向可见的同类同名条目")
            sequences.append(previous["visibility_sequence"])
        item = {**body, "id": "kbi_" + packet_digest(body), "visibility_sequence": max(sequences)}
        if not any(i["id"] == item["id"] for i in result):
            result.append(item)
        validate_knowledge_limits(result)
    return validate_knowledge_limits(result)


class KnowledgeBranch(BaseModel):
    model_config = ConfigDict(extra="forbid")
    id: str = Field(pattern=r"^kbr_[0-9a-f]{32}$")
    group_id: str
    name: str = Field(min_length=1, max_length=200)
    created_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))


class KnowledgeDraft(BaseModel):
    model_config = ConfigDict(extra="forbid")
    group_id: str
    branch_id: str = Field(pattern=r"^kbr_[0-9a-f]{32}$")
    parent_version_id: str = Field(pattern=r"^kbv_[0-9a-f]{64}$")
    baseline_version_id: str = Field(pattern=r"^kbv_[0-9a-f]{64}$")
    group_audio_ids: list[str] = Field(max_length=1000)
    items: list[KnowledgeItem] = Field(max_length=MAX_KNOWLEDGE_ITEMS)

    @model_validator(mode="after")
    def valid_limits(self):
        validate_knowledge_limits([i.model_dump(mode="json") for i in self.items])
        return self


class KnowledgeVersion(KnowledgeDraft):
    schema_version: Literal["1.0"] = "1.0"
    id: str = Field(pattern=r"^kbv_[0-9a-f]{64}$")
    parent_version_id: str | None = None
    baseline_version_id: str | None = None
    created_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    origin: Literal["genesis", "agent"]
    source_run_id: str | None = None
    source_audio_id: str | None = None
    source_node_id: str | None = None
    source_checkpoint_sha256: str | None = None
    digest: str = Field(pattern=r"^[0-9a-f]{64}$")

    @model_validator(mode="after")
    def valid_digest(self):
        body = self.model_dump(mode="json", exclude={"id", "digest"})
        if self.digest != packet_digest(body) or self.id != "kbv_" + self.digest:
            raise ValueError("知识版本摘要无效")
        if self.origin == "agent" and not all(
            (
                self.source_run_id,
                self.source_audio_id,
                self.source_node_id,
                self.source_checkpoint_sha256,
            )
        ):
            raise ValueError("知识版本缺少运行来源")
        return self


def new_version(**values):
    values.setdefault("schema_version", "1.0")
    values.setdefault("parent_version_id", None)
    values.setdefault("baseline_version_id", None)
    values.setdefault("source_run_id", None)
    values.setdefault("source_audio_id", None)
    values.setdefault("source_node_id", None)
    values.setdefault("source_checkpoint_sha256", None)
    values.setdefault("created_at", datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"))
    digest = packet_digest(values)
    return KnowledgeVersion.model_validate({**values, "id": "kbv_" + digest, "digest": digest})


def validate_order(previous, current):
    if current[: len(previous)] != previous:
        raise ValueError("音频组顺序已改变，请新建知识分支")
