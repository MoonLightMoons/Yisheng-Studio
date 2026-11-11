"""Frozen, bounded group text independent of ASR implementation."""

import json
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from .agent_translation import packet_digest
from .current_text import read_current_text
from .transcript import Transcript

MAX_CORPUS_CHARACTERS = 1000000
MAX_CORPUS_BYTES = 8 * 1024 * 1024
MAX_CORPUS_SEGMENTS = 100000


class CorpusSegment(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    id: str = Field(min_length=1, max_length=128)
    text: str = Field(min_length=1, max_length=100000)


class CorpusMember(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    audio_id: str = Field(min_length=1, max_length=128)
    sequence: int = Field(ge=1, le=1000)
    run_id: str = Field(pattern=r"^wfr_[0-9a-f]{32}$")
    source_node_id: str
    node_id: str
    port: str
    language: str
    segments: list[CorpusSegment] = Field(min_length=1, max_length=100000)
    transcript: Transcript


class GroupCorpus(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    version: Literal["1"] = "1"
    group_id: str = Field(pattern=r"^grp_[0-9a-f]{32}$")
    group_revision: int = Field(ge=1)
    mode: Literal["shared", "continuous", "independent"]
    members: list[CorpusMember] = Field(min_length=1, max_length=1000)
    digest: str = Field(pattern=r"^[0-9a-f]{64}$")

    @model_validator(mode="after")
    def bounded(self):
        if [m.sequence for m in self.members] != list(range(1, len(self.members) + 1)):
            raise ValueError("组文本顺序无效")
        if len({m.audio_id for m in self.members}) != len(self.members):
            raise ValueError("组文本成员重复")
        if sum(len(s.text) for m in self.members for s in m.segments) > MAX_CORPUS_CHARACTERS:
            raise ValueError("组文本超过100万字符限制")
        if sum(len(m.segments) for m in self.members) > MAX_CORPUS_SEGMENTS:
            raise ValueError("组文本片段数超限")
        for member in self.members:
            items, language = read_current_text(member.transcript)
            if items != [s.model_dump() for s in member.segments] or language != member.language:
                raise ValueError("冻结转写与当前文本不一致")
        if (
            len(
                json.dumps(
                    self.model_dump(mode="json"), ensure_ascii=False, separators=(",", ":")
                ).encode()
            )
            > MAX_CORPUS_BYTES
        ):
            raise ValueError("组文本超过8MiB限制")
        if packet_digest(self.model_dump(mode="json", exclude={"digest"})) != self.digest:
            raise ValueError("组文本摘要无效")
        return self


def build_corpus(body):
    return GroupCorpus.model_validate({**body, "digest": packet_digest(body)}).model_dump(
        mode="json"
    )


def corpus_text(packet):
    corpus = GroupCorpus.model_validate(packet)
    return "\n\n".join(
        f"[{m.audio_id}]\n" + "\n".join(s.text for s in m.segments) for m in corpus.members
    )
