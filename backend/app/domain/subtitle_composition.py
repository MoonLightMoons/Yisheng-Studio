"""Explicit two-input subtitle composition and its lossless transcript projection."""

from dataclasses import dataclass
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict

from .current_text import CURRENT_TEXT_KEY, CURRENT_TEXT_LINES_KEY, read_current_text
from .node_execution import NodeExecutionError
from .transcript import Transcript

MAX_SUBTITLE_JSON_BYTES = 32 * 1024 * 1024
SubtitleOrder = Literal["first_second", "second_first"]


class SubtitleComposition(BaseModel):
    model_config = ConfigDict(extra="forbid")
    schema_version: Literal["1.0"] = "1.0"
    order: SubtitleOrder = "first_second"
    first: Transcript
    second: Transcript


def project_composition(composition: SubtitleComposition) -> Transcript:
    first, second = composition.first, composition.second
    if first.project_id != second.project_id:
        raise NodeExecutionError(
            "SUBTITLE_SOURCE_MISMATCH", "字幕组合的两路文本必须属于同一项目和音频来源"
        )
    if not first.segments or not second.segments:
        raise NodeExecutionError("SUBTITLE_INPUT_EMPTY", "字幕组合的两路文本均不能为空")
    for transcript in (first, second):
        ids = [segment.id for segment in transcript.segments]
        if any(not identifier for identifier in ids) or len(set(ids)) != len(ids):
            raise NodeExecutionError(
                "SUBTITLE_SEGMENTS_MISMATCH", "字幕组合的片段 ID 必须非空且唯一"
            )
    first_items, first_language = read_current_text(first)
    second_items, second_language = read_current_text(second)
    first_by_id = {item["id"]: item["text"] for item in first_items}
    second_by_id = {item["id"]: item["text"] for item in second_items}
    if first_by_id.keys() != second_by_id.keys():
        raise NodeExecutionError("SUBTITLE_SEGMENTS_MISMATCH", "字幕组合的两路片段 ID 集合必须一致")
    second_segments = {segment.id: segment for segment in second.segments}
    result = first.model_copy(deep=True)
    result.metadata[CURRENT_TEXT_KEY] = {
        "version": "2",
        "view": "lines",
        "language": first_language if first_language == second_language else "mul",
    }
    for segment in result.segments:
        other = second_segments[segment.id]
        if (segment.start, segment.end) != (other.start, other.end):
            raise NodeExecutionError(
                "SUBTITLE_TIMESTAMPS_MISMATCH", "字幕组合的同 ID 片段时间范围必须完全一致"
            )
        rows = [
            {"text": first_by_id[segment.id], "language": first_language},
            {"text": second_by_id[segment.id], "language": second_language},
        ]
        if composition.order == "second_first":
            rows.reverse()
        segment.metadata[CURRENT_TEXT_LINES_KEY] = rows
    read_current_text(result)
    return result


class SubtitleCompositionDocument(BaseModel):
    model_config = ConfigDict(extra="forbid")
    composition: SubtitleComposition
    transcript: Transcript

    def validated_bytes(self, *, project_id=None):
        if project_id is not None and self.composition.first.project_id != project_id:
            raise NodeExecutionError(
                "SUBTITLE_SOURCE_MISMATCH", "字幕组合的文本与当前项目来源不一致"
            )
        expected = project_composition(self.composition)
        if self.transcript.model_dump(mode="json") != expected.model_dump(mode="json"):
            raise NodeExecutionError("CURRENT_TEXT_INVALID", "字幕组合当前文本与输入快照不一致")
        payload = self.model_dump_json().encode("utf-8")
        if len(payload) > MAX_SUBTITLE_JSON_BYTES:
            raise NodeExecutionError("SUBTITLE_TEXT_LIMIT_EXCEEDED", "字幕组合数据超出大小限制")
        return payload


@dataclass(frozen=True)
class SubtitleCompositionData:
    path: Path
    transcript: Transcript
    composition: SubtitleComposition

    @property
    def suffix(self):
        return ".json"

    @property
    def media_type(self):
        return "application/json"

    def document(self):
        return SubtitleCompositionDocument(composition=self.composition, transcript=self.transcript)
