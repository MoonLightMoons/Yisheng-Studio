"""Explicit text views, independent of the node that produced a transcript."""

from .node_execution import NodeExecutionError

CURRENT_TEXT_KEY = "current_text"
MAX_CURRENT_TEXT_LINE_CHARACTERS = 100_000
MAX_CURRENT_TEXT_CHARACTERS = 1_000_000
MAX_CURRENT_TEXT_SEGMENTS = 100_000
CURRENT_TEXT_LINES_KEY = "current_text_lines"


def _valid_language(value):
    return (
        isinstance(value, str)
        and 0 < len(value) <= 32
        and value == value.strip()
        and not any(ord(char) < 32 or ord(char) == 127 for char in value)
    )


def _read_lines(transcript, marker):
    if (
        set(marker) != {"version", "view", "language"}
        or marker.get("view") != "lines"
        or not _valid_language(marker.get("language"))
    ):
        raise NodeExecutionError("CURRENT_TEXT_INVALID", "转写当前文本声明无效")
    if len(transcript.segments) > MAX_CURRENT_TEXT_SEGMENTS:
        raise NodeExecutionError("SUBTITLE_TEXT_LIMIT_EXCEEDED", "字幕组合文本超出大小限制")
    items, languages, total = [], set(), 0
    for segment in transcript.segments:
        rows = segment.metadata.get(CURRENT_TEXT_LINES_KEY)
        if rows is None:
            raise NodeExecutionError("CURRENT_TEXT_MISSING", "转写当前文本不完整")
        if not isinstance(rows, list) or len(rows) != 2:
            raise NodeExecutionError("CURRENT_TEXT_INVALID", "转写当前文本行声明无效")
        texts = []
        for row in rows:
            if (
                not isinstance(row, dict)
                or set(row) != {"text", "language"}
                or not _valid_language(row.get("language"))
            ):
                raise NodeExecutionError("CURRENT_TEXT_INVALID", "转写当前文本行声明无效")
            value = row["text"]
            if not isinstance(value, str) or not value.strip():
                raise NodeExecutionError("CURRENT_TEXT_MISSING", "转写当前文本不完整")
            total += len(value)
            if len(value) > MAX_CURRENT_TEXT_LINE_CHARACTERS or total > MAX_CURRENT_TEXT_CHARACTERS:
                raise NodeExecutionError("SUBTITLE_TEXT_LIMIT_EXCEEDED", "字幕组合文本超出大小限制")
            languages.add(row["language"])
            texts.append(value)
        items.append({"id": segment.id, "text": "\n".join(texts)})
    language = next(iter(languages)) if len(languages) == 1 else "mul"
    if marker["language"] != language:
        raise NodeExecutionError("CURRENT_TEXT_INVALID", "转写当前文本语言声明不一致")
    return items, language


TEXT_FIELDS = frozenset({"source_text", "normalized_text", "translated_text"})


def read_current_text(transcript):
    from .workflow import validate_workflow_transcript

    validate_workflow_transcript(transcript)
    marker = transcript.metadata.get(CURRENT_TEXT_KEY)
    if isinstance(marker, dict) and marker.get("version") == "2":
        return _read_lines(transcript, marker)
    if CURRENT_TEXT_KEY not in transcript.metadata:
        field, language = "source_text", transcript.language
    elif (
        not isinstance(marker, dict)
        or set(marker) != {"version", "field", "language"}
        or marker.get("version") != "1"
        or not isinstance(marker.get("field"), str)
        or marker.get("field") not in TEXT_FIELDS
        or not isinstance(marker.get("language"), str)
        or not marker["language"]
        or len(marker["language"]) > 32
        or marker["language"] != marker["language"].strip()
        or any(ord(char) < 32 or ord(char) == 127 for char in marker["language"])
    ):
        raise NodeExecutionError("CURRENT_TEXT_INVALID", "转写当前文本声明无效")
    else:
        field, language = marker["field"], marker["language"]
    items = []
    for segment in transcript.segments:
        text = getattr(segment, field)
        if not isinstance(text, str) or not text.strip():
            raise NodeExecutionError("CURRENT_TEXT_MISSING", "转写当前文本不完整")
        items.append({"id": segment.id, "text": text})
    return items, language


def with_current_text(transcript, field, language):
    result = transcript.model_copy(deep=True)
    result.metadata[CURRENT_TEXT_KEY] = {"version": "1", "field": field, "language": language}
    read_current_text(result)
    return result
