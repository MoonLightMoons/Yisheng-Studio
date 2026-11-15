"""Bounded JSON agent; no external tools, partial success, or ambiguous IO replay."""

from __future__ import annotations

import asyncio
import copy
import json
from dataclasses import dataclass

import httpx

from ..application.execution_logging import emit, register_secrets, span
from ..domain.group_corpus import MAX_CORPUS_CHARACTERS
from ..domain.node_execution import NodeExecutionCancelled, NodeExecutionError
from . import llm_translation as baseline
from .agent_translation_protocol import (
    MAX_REQUEST_BYTES,
    MAX_RESPONSE_BYTES,
    MAX_TOTAL_OUTPUT_BYTES,
    REVIEW_CATEGORIES,
    SCHEMAS,
    SYSTEM_MESSAGE,
    TOOL_SCHEMAS,
)
from .private_http import PRIVATE_HTTP, ensure_private_http_filters


class AgentTranslationError(NodeExecutionError):
    def __init__(self, code, message, *, correction=None):
        self.correction = correction
        super().__init__(f"AGENT_TRANSLATION_{code}", message)


class AgentTranslationCancelled(NodeExecutionCancelled):
    def __init__(self):
        super().__init__(
            "AGENT_TRANSLATION_CANCELLED", "本地 Agent 翻译请求已停止；已发送请求可能仍被服务端处理"
        )


@dataclass(frozen=True)
class AgentTranslationResult:
    translations: dict[str, str]
    language: str
    request_count: int
    usage: dict[str, int]
    memory_candidates: list[dict]
    review_summary: dict
    knowledge_items: list[dict] | None = None


def _client():
    client = httpx.AsyncClient(follow_redirects=False, trust_env=False, timeout=None)
    ensure_private_http_filters()
    return client


def _fail(code="OUTPUT_INVALID", message="Agent 返回内容不符合当前阶段协议", *, correction=None):
    raise AgentTranslationError(code, message, correction=correction)


def _encoded(value):
    return json.dumps(value, ensure_ascii=False, allow_nan=False).encode("utf-8")


def _content(envelope):
    if not isinstance(envelope, dict):
        _fail("RESPONSE_INVALID")
    choices = envelope.get("choices")
    if not isinstance(choices, list) or not choices or not isinstance(choices[0], dict):
        _fail("RESPONSE_INVALID")
    choice = choices[0]
    message = choice.get("message")
    if not isinstance(message, dict) or message.get("role", "assistant") != "assistant":
        _fail("RESPONSE_INVALID")
    if (
        message.get("refusal") is not None
        or message.get("tool_calls") not in (None, [])
        or message.get("function_call") is not None
    ):
        _fail("REFUSED", "Agent 服务拒绝请求或返回不支持的原生工具调用")
    if choice.get("finish_reason", "stop") != "stop":
        _fail("INCOMPLETE", "Agent 服务未完整生成结果")
    value = message.get("content")
    if not isinstance(value, str):
        _fail()
    lines = value.strip().splitlines()
    if len(lines) >= 3 and lines[0].lower() in {"```", "```json"} and lines[-1] == "```":
        value = "\n".join(lines[1:-1])
    try:
        parsed = baseline._json(value)
        if not isinstance(parsed, dict):
            raise ValueError
        return parsed
    except (ValueError, TypeError, UnicodeError, RecursionError):
        _fail()


def _sources(items, corpus, source_id):
    """Index frozen text; only current and completed predecessors can prove claims."""
    sources = {source_id: {item["id"]: item["text"] for item in items}}
    permitted = {source_id}
    index = []
    members = [] if corpus is None else corpus.get("members")
    if not isinstance(members, list) or len(members) > 1000:
        _fail("INPUT_INVALID", "Agent 组语料无效或超出限制")
    current_sequence = None
    for member in members:
        if not isinstance(member, dict):
            _fail("INPUT_INVALID", "Agent 组语料无效")
        if member.get("audio_id") == source_id:
            current_sequence = member.get("sequence")
    total = 0
    seen = set()
    for member in members:
        audio_id, segments, sequence = (
            member.get("audio_id"),
            member.get("segments"),
            member.get("sequence"),
        )
        if (
            not isinstance(audio_id, str)
            or not audio_id
            or audio_id in seen
            or type(sequence) is not int
            or not isinstance(segments, list)
        ):
            _fail("INPUT_INVALID", "Agent 组语料来源无效")
        seen.add(audio_id)
        texts = {}
        for segment in segments:
            if (
                not isinstance(segment, dict)
                or set(segment) != {"id", "text"}
                or not isinstance(segment["id"], str)
                or not segment["id"]
                or not isinstance(segment["text"], str)
                or segment["id"] in texts
            ):
                _fail("INPUT_INVALID", "Agent 组语料片段无效")
            total += len(segment["text"])
            if total > MAX_CORPUS_CHARACTERS:
                _fail("INPUT_INVALID", "Agent 组语料超出安全大小限制")
            texts[segment["id"]] = segment["text"]
        if audio_id != source_id:
            sources[audio_id] = texts
        predecessor = (
            type(current_sequence) is int
            and sequence < current_sequence
            and isinstance(member.get("run_id"), str)
            and bool(member["run_id"])
        )
        if predecessor:
            permitted.add(audio_id)
        index.append(
            {
                "source_id": audio_id,
                "sequence": sequence,
                "segments": len(texts),
                "evidence_allowed": audio_id in permitted,
            }
        )
    sources = {key: value for key, value in sources.items() if key in permitted}
    return sources, permitted, [entry for entry in index if entry["evidence_allowed"]]


def _validate_translation_ids(value, expected):
    """Only trusted requested IDs may be included in bounded retry feedback."""
    entries = value.get("translations")
    if not isinstance(entries, list):
        return  # The ordinary stage parser supplies the generic protocol error.
    ids = [
        entry["id"]
        for entry in entries
        if isinstance(entry, dict) and isinstance(entry.get("id"), str)
    ]
    received = set(ids)
    missing = sorted(expected - received)
    unknown_count = len(received - expected)
    duplicate_count = len(ids) - len(received)
    malformed_count = len(entries) - len(ids)
    if missing or unknown_count or duplicate_count or malformed_count:
        _fail(
            correction={
                "code": "TRANSLATION_IDS_INVALID",
                "missing_ids": missing[:20],
                "missing_count": len(missing),
                "missing_ids_truncated": len(missing) > 20,
                "unknown_id_count": unknown_count,
                "duplicate_id_count": duplicate_count,
                "malformed_item_count": malformed_count,
            }
        )


def _validate_repair_ids(value, expected, references):
    """Permit only exact, known read-only reference echoes in repair responses."""
    entries = value.get("translations")
    if not isinstance(entries, list):
        return expected  # The ordinary parser rejects malformed response structure.
    received = {
        entry["id"]
        for entry in entries
        if isinstance(entry, dict) and isinstance(entry.get("id"), str)
    }
    reference_ids = {key for key in references if key in received}
    response_ids = expected | reference_ids
    _validate_translation_ids(value, response_ids)
    changed = {
        entry["id"]
        for entry in entries
        if entry["id"] in reference_ids and entry.get("translation") != references[entry["id"]]
    }
    if changed:
        # IDs originate from this round's trusted reference mapping, never unknown output.
        trusted_ids = sorted(key for key in references if key in changed)
        _fail(
            correction={
                "code": "READ_ONLY_REFERENCE_CHANGED",
                "reference_ids": trusted_ids[:20],
                "reference_count": len(trusted_ids),
                "reference_ids_truncated": len(trusted_ids) > 20,
            }
        )
    return response_ids


class _Session:
    def __init__(self, client, connection, api_key, model, parameters, options, attempts):
        self.client, self.connection, self.api_key = client, connection, api_key
        self.model, self.parameters, self.options, self.attempts = (
            model,
            parameters,
            options,
            attempts,
        )
        self.count, self.usage, self.tool_steps, self.retrieved = 0, {}, 0, 0

    async def request(self, stage, data, validate):
        correction = None
        for attempt in range(self.attempts):
            if self.count >= self.options.max_requests:
                _fail("BUDGET_EXHAUSTED", "Agent 请求预算耗尽；未产出部分成功结果")
            supplied = {"stage": stage, "schema": SCHEMAS[stage], **data}
            if correction is not None:
                supplied["protocol_correction"] = correction
            payload = {
                "model": self.model,
                "messages": [
                    {"role": "system", "content": SYSTEM_MESSAGE},
                    {"role": "user", "content": _encoded(supplied).decode("utf-8")},
                ],
                **self.parameters,
            }
            if len(_encoded(payload)) > MAX_REQUEST_BYTES:
                _fail("REQUEST_TOO_LARGE", "Agent 单次请求超出安全大小限制")
            with span(
                "request",
                adapter="agent_translation",
                model=self.model,
                stage=stage,
                service_origin=baseline._service_origin(self.connection.base_url),
                attempt=attempt + 1,
                segment_ids=[item["id"] for item in data.get("items", [])],
                body=payload,
            ) as scope:
                self.count += 1
                self.client.cookies.clear()
                async with self.client.stream(
                    "POST",
                    self.connection.base_url.rstrip("/") + "/chat/completions",
                    headers={"Authorization": f"Bearer {self.api_key}"},
                    json=payload,
                ) as response:
                    status = response.status_code
                    scope.update(
                        http_status=status,
                        upstream_request_id=baseline._upstream_id(
                            response.headers.get("x-request-id")
                        ),
                    )
                    emit(
                        "request.headers",
                        http_status=status,
                        upstream_request_id=baseline._upstream_id(
                            response.headers.get("x-request-id")
                        ),
                    )
                    if not 200 <= status < 300:
                        if (status == 429 or 500 <= status <= 599) and attempt + 1 < self.attempts:
                            scope.update(
                                outcome="failed",
                                error_code="AGENT_TRANSLATION_HTTP_ERROR",
                                http_status=status,
                            )
                            emit(
                                "request.retry",
                                outcome="failed",
                                error_code="AGENT_TRANSLATION_HTTP_ERROR",
                                http_status=status,
                            )
                            await asyncio.sleep(
                                baseline._retry_after(response.headers.get("Retry-After"), attempt)
                            )
                            continue
                        _fail("HTTP_ERROR", f"Agent 服务请求失败（HTTP {status}）")
                    body = bytearray()
                    async for chunk in response.aiter_bytes():
                        if len(body) + len(chunk) > MAX_RESPONSE_BYTES:
                            _fail("RESPONSE_TOO_LARGE", "Agent 服务响应超出安全大小限制")
                        body.extend(chunk)
                try:
                    try:
                        envelope = baseline._json(body)
                    except (ValueError, UnicodeError, RecursionError):
                        _fail("RESPONSE_INVALID")
                    if isinstance(envelope, dict) and isinstance(envelope.get("usage"), dict):
                        for key in ("prompt_tokens", "completion_tokens", "total_tokens"):
                            value = envelope["usage"].get(key)
                            if type(value) is int and value >= 0:
                                self.usage[key] = self.usage.get(key, 0) + value
                    baseline._trace_envelope(envelope, status, scope)
                    return validate(_content(envelope))
                except AgentTranslationError as error:
                    scope.update(
                        reason=error.correction["code"] if error.correction else error.code
                    )
                    if (
                        error.code
                        not in {
                            "AGENT_TRANSLATION_OUTPUT_INVALID",
                            "AGENT_TRANSLATION_RESPONSE_INVALID",
                        }
                        or attempt + 1 == self.attempts
                    ):
                        raise
                    correction = error.correction or {
                        "code": "RESPONSE_JSON_INVALID"
                        if error.code == "AGENT_TRANSLATION_RESPONSE_INVALID"
                        else "STAGE_OUTPUT_INVALID"
                    }
                    scope.update(outcome="failed", error_code=error.code)
                    emit("request.retry", outcome="failed", error_code=error.code)
                    await asyncio.sleep(0)

    def tool(self, action, sources):
        if self.tool_steps >= self.options.max_tool_steps:
            _fail("TOOL_BUDGET_EXHAUSTED", "Agent 本地检索步数预算耗尽")
        self.tool_steps += 1
        matches = []
        if action.get("action") == "search":
            if (
                set(action) != {"action", "query", "limit"}
                or not isinstance(action["query"], str)
                or not 1 <= len(action["query"]) <= 256
                or type(action["limit"]) is not int
                or not 1 <= action["limit"] <= 20
            ):
                _fail("TOOL_INVALID", "Agent 本地搜索参数无效")
            for source, segments in sources.items():
                for segment, text in segments.items():
                    if action["query"].casefold() in text.casefold():
                        matches.append({"source_id": source, "segment_id": segment, "text": text})
                        if len(matches) == action["limit"]:
                            break
                if len(matches) == action["limit"]:
                    break
        elif action.get("action") == "read":
            if (
                set(action) != {"action", "source_id", "segment_ids"}
                or not isinstance(action["source_id"], str)
                or action["source_id"] not in sources
                or not isinstance(action["segment_ids"], list)
                or not 1 <= len(action["segment_ids"]) <= 20
                or any(
                    not isinstance(value, str) or value not in sources[action["source_id"]]
                    for value in action["segment_ids"]
                )
            ):
                _fail("TOOL_INVALID", "Agent 本地读取参数无效")
            matches = [
                {
                    "source_id": action["source_id"],
                    "segment_id": value,
                    "text": sources[action["source_id"]][value],
                }
                for value in dict.fromkeys(action["segment_ids"])
            ]
        else:
            _fail("TOOL_INVALID", "Agent 仅支持本地只读搜索和读取")
        size = sum(len(value["text"]) for value in matches)
        if self.retrieved + size > self.options.max_retrieval_characters:
            _fail("TOOL_BUDGET_EXHAUSTED", "Agent 本地检索字符预算耗尽")
        self.retrieved += size
        return matches


def _review(value, expected):
    def invalid():
        _fail(
            correction={
                "code": "REVIEW_SCHEMA_INVALID",
                "required_issue_fields": ["id", "reason", "category"],
                "issue_categories": list(REVIEW_CATEGORIES),
                "suggestion_category": "style",
            }
        )

    if (
        set(value) not in ({"passed", "issues"}, {"passed", "issues", "suggestions"})
        or type(value.get("passed")) is not bool
        or not isinstance(value.get("issues"), list)
        or not isinstance(value.get("suggestions", []), list)
    ):
        invalid()
    blocking, suggestions = [], []
    seen_issues, seen_suggestions = set(), set()
    for field in ("issues", "suggestions"):
        for issue in value.get(field, []):
            if (
                not isinstance(issue, dict)
                or set(issue) != {"id", "reason", "category"}
                or not isinstance(issue["id"], str)
                or issue["id"] not in expected
                or not isinstance(issue["reason"], str)
                or not 1 <= len(issue["reason"].strip()) <= 2000
                or not isinstance(issue["category"], str)
                or issue["category"] not in REVIEW_CATEGORIES
                or (field == "suggestions" and issue["category"] != "style")
            ):
                invalid()
            seen = (
                seen_suggestions
                if field == "suggestions" or issue["category"] == "style"
                else seen_issues
            )
            if issue["id"] in seen:
                invalid()
            seen.add(issue["id"])
            (suggestions if issue["category"] == "style" else blocking).append(dict(issue))
    if value["passed"] and blocking:
        invalid()
    if not value["passed"] and not blocking and not suggestions:
        invalid()
    return {"passed": not blocking, "issues": blocking, "suggestions": suggestions}


def _review_history_entry(round_number, issues, fixed):
    """At most 16 KiB per round, retaining complete issue/actual-repair pairs."""
    entry = {
        "round": round_number,
        "issues": [],
        "repairs": [],
        "omitted_count": 0,
        "truncated": False,
    }
    for issue in issues:
        repair = {"id": issue["id"], "translation": fixed[issue["id"]]}
        candidate = {
            **entry,
            "issues": [*entry["issues"], dict(issue)],
            "repairs": [*entry["repairs"], repair],
        }
        if len(_encoded(candidate)) <= 16000:
            entry = candidate
        else:
            entry["omitted_count"] += 1
            entry["truncated"] = True
    return entry


async def _run(
    records,
    blanks,
    context,
    source_language,
    connection,
    api_key,
    model,
    batch_size,
    max_batch_characters,
    context_segments,
    max_attempts,
    additional_parameters,
    options,
    corpus,
    memory,
    source_id,
    knowledge_items=None,
    group_audio_ids=None,
    visibility_sequence=None,
):
    sources, permitted, index = _sources(records, corpus, source_id)
    prior = [] if memory is None else memory.get("items")
    # Frozen historical memory can reference earlier runs outside this group's corpus.
    # Its integrity is validated by the node; newly generated claims are always grounded here.
    if not isinstance(prior, list) or len(prior) > 500:
        _fail("MEMORY_INVALID", "Agent 冻结记忆格式无效")
    prior = copy.deepcopy(prior)
    translated, language, reviews, repairs = dict(blanks), None, 0, 0
    issues_found = 0
    suggestions, suggestion_count = [], 0
    output_bytes = sum(len(text.encode("utf-8")) for text in blanks.values())
    if output_bytes > MAX_TOTAL_OUTPUT_BYTES:
        _fail("RESPONSE_TOO_LARGE", "Agent 翻译结果总量超出安全大小限制")
    async with _client() as client:
        session = _Session(
            client, connection, api_key, model, additional_parameters, options, max_attempts
        )
        from ..domain.agent_translation import packet_digest
        from ..domain.knowledge import (
            KnowledgeItem,
            knowledge_conflicts,
            knowledge_metadata,
            propose_items,
            validate_knowledge_limits,
            visible_items,
        )

        persistent = knowledge_items is not None
        fallback_order = [
            member["audio_id"]
            for member in sorted(
                (corpus or {}).get("members", []), key=lambda member: member["sequence"]
            )
            if member["audio_id"] in sources
        ]
        order = list(group_audio_ids or fallback_order or sources)
        if source_id not in order:
            _fail("INPUT_INVALID", "当前来源不在知识组顺序中")
        sequence = (
            visibility_sequence if visibility_sequence is not None else order.index(source_id) + 1
        )
        if (
            type(sequence) is not int
            or not 1 <= sequence <= len(order)
            or order[sequence - 1] != source_id
        ):
            _fail("INPUT_INVALID", "知识组来源顺序无效")
        sources = {key: value for key, value in sources.items() if key in order[:sequence]}
        if persistent:
            prior = [
                item
                for item in prior
                if all(evidence["source_id"] in order[:sequence] for evidence in item["evidence"])
            ]
        index = [entry for entry in index if entry["source_id"] in sources]
        try:
            draft = [
                KnowledgeItem.model_validate(item).model_dump(mode="json")
                for item in (knowledge_items or [])
            ]
            validate_knowledge_limits(draft)
        except (ValueError, TypeError):
            _fail("MEMORY_INVALID", "冻结知识无效")
        # Legacy packets have already been validated by the runtime. Keep their evidence
        # as a trusted baseline, never use it to authorize new quotes.
        for legacy in prior:
            body = {**legacy, "certainty": "inferred", "supersedes": []}
            item = {**body, "id": "kbi_" + packet_digest(body), "visibility_sequence": 1}
            if not persistent and not any(old["id"] == item["id"] for old in draft):
                draft.append(item)
        merged = prior[:]
        initial_ids = {item["id"] for item in draft}
        memory_queries, memory_proposals, legacy_analysis_proposals = 0, 0, 0
        last_tool = None

        def visible():
            return visible_items(draft, sequence)

        def presented(item):
            metadata = knowledge_metadata(item, visible())
            return {
                **copy.deepcopy(item),
                "supersedes": metadata["supersedes"],
                "superseded_by": metadata["superseded_by"],
                "conflicts_with": metadata["conflicts"],
            }

        def consume_result(value):
            size = len(_encoded(value).decode("utf-8"))
            if session.retrieved + size > options.max_retrieval_characters:
                _fail("TOOL_BUDGET_EXHAUSTED", "Agent 本地检索字符预算耗尽")
            session.retrieved += size
            return value

        def propose(proposals):
            nonlocal draft, merged, memory_proposals
            memory_proposals += 1
            if not isinstance(proposals, list) or not 1 <= len(proposals) <= 100:
                _fail("MEMORY_INVALID", "Agent 知识提案批次无效")
            try:
                updated = propose_items(draft, proposals, sources, order, sequence)
            except (ValueError, TypeError):
                _fail("MEMORY_INVALID", "Agent 知识提案或证据无效")
            old_ids = {item["id"] for item in draft}
            results = []
            for raw in proposals:
                from ..domain.knowledge import KnowledgeProposal

                body = KnowledgeProposal.model_validate(raw).model_dump(mode="json")
                item_id = "kbi_" + packet_digest(body)
                updated_item = next(item for item in updated if item["id"] == item_id)
                conflicts = knowledge_conflicts(updated_item, visible_items(updated, sequence))
                results.append(
                    {
                        "id": item_id,
                        "status": "existing"
                        if item_id in old_ids
                        else ("conflict" if conflicts else "added"),
                        "conflicts_with": conflicts,
                    }
                )
                old_ids.add(item_id)
            # Validate capacity before committing the entire proposal batch.
            new_legacy = merged[:]
            for item in visible_items(updated, sequence):
                if item["id"] in {entry["id"] for entry in draft}:
                    continue
                legacy = {
                    key: copy.deepcopy(item[key]) for key in ("kind", "key", "value", "evidence")
                }
                if legacy not in new_legacy:
                    new_legacy.append(legacy)
            if persistent:
                if len({item["id"] for item in updated} - initial_ids) > options.max_memory_items:
                    _fail("MEMORY_BUDGET_EXHAUSTED", "Agent 本次新增知识预算耗尽")
                new_legacy = (
                    new_legacy[-options.max_memory_items :] if options.max_memory_items else []
                )
            elif len(new_legacy) > options.max_memory_items:
                _fail("MEMORY_BUDGET_EXHAUSTED", "Agent 记忆预算不足以保留既有记忆及冲突证据")
            draft, merged = updated, new_legacy
            emit(
                "knowledge.proposal",
                proposal_count=len(results),
                accepted_count=len(results),
                count=len({item["id"] for item in updated} - initial_ids),
            )
            return {
                "action": "propose_memory",
                "results": results,
                "draft": {
                    "item_count": len(visible()),
                    "added_count": len({item["id"] for item in updated} - initial_ids),
                },
            }

        def tool(action):
            nonlocal memory_queries
            name = action.get("action")
            if name not in {"query_memory", "propose_memory"}:
                return session.tool(action, sources)
            if session.tool_steps >= options.max_tool_steps:
                _fail("TOOL_BUDGET_EXHAUSTED", "Agent 本地工具步数预算耗尽")
            session.tool_steps += 1
            if name == "propose_memory":
                if set(action) != {"action", "proposals"}:
                    _fail("TOOL_INVALID", "Agent 知识提案参数无效")
                if not isinstance(action["proposals"], list) or any(
                    not isinstance(item, dict) or "certainty" not in item
                    for item in action["proposals"]
                ):
                    _fail("MEMORY_INVALID", "Agent 知识提案必须显式声明确定性")
                return propose(action["proposals"])
            if (
                set(action) != {"action", "query", "kinds", "limit"}
                or not isinstance(action["query"], str)
                or not 1 <= len(action["query"]) <= 256
                or not isinstance(action["kinds"], list)
                or not action["kinds"]
                or any(
                    kind not in {"term", "character", "relationship", "plot"}
                    for kind in action["kinds"]
                )
                or type(action["limit"]) is not int
                or not 1 <= action["limit"] <= 20
            ):
                _fail("TOOL_INVALID", "Agent 知识查询参数无效")
            memory_queries += 1
            matches = [
                copy.deepcopy(item)
                for item in visible()
                if item["kind"] in action["kinds"]
                and action["query"].casefold() in (item["key"] + " " + item["value"]).casefold()
            ]
            matches = [presented(item) for item in matches]
            return consume_result(
                {
                    "action": name,
                    "items": matches[: action["limit"]],
                    "truncated": len(matches) > action["limit"],
                }
            )

        async def stage_request(stage, data, validate, *, round_number=None):
            with span(
                "stage",
                adapter="agent_translation",
                stage=stage,
                round=round_number,
                segment_ids=[item["id"] for item in data.get("items", [])],
            ):
                value = await stage_request_inner(stage, data, validate)
                if stage == "review":
                    emit(
                        "review.completed",
                        round=round_number,
                        outcome="passed" if value["passed"] else "issues_found",
                        issue_count=len(value["issues"]),
                        suggestion_count=len(value["suggestions"]),
                        segment_ids=[issue["id"] for issue in value["issues"]],
                        body={"issues": value["issues"], "suggestions": value["suggestions"]},
                    )
                elif stage == "repair":
                    emit(
                        "repair.completed",
                        round=round_number,
                        segment_ids=sorted(value[0]),
                        repair_count=len(value[0]),
                        body={"repairs": value[0]},
                    )
                return value

        async def stage_request_inner(stage, data, validate):
            nonlocal last_tool
            while True:
                supplied = {
                    **data,
                    "memory_summary": {
                        "visible_count": len(visible()),
                        "draft_item_count": len(visible()),
                    },
                    "tools": TOOL_SCHEMAS,
                    "remaining_tool_steps": options.max_tool_steps - session.tool_steps,
                    "remaining_requests": options.max_requests - session.count,
                    "remaining_memory_items": max(
                        0,
                        options.max_memory_items
                        - (
                            len({item["id"] for item in draft} - initial_ids)
                            if persistent
                            else len(merged)
                        ),
                    ),
                }
                if last_tool is not None:
                    supplied["tool_result"] = last_tool
                text = " ".join(item["text"] for item in data.get("items", []))
                relevant = []
                for item in visible():
                    if (
                        item["kind"] not in {"term", "character"}
                        or item["key"].casefold() not in text.casefold()
                    ):
                        continue
                    item = presented(item)
                    size = len(_encoded(item).decode("utf-8"))
                    if session.retrieved + size > options.max_retrieval_characters:
                        break
                    relevant.append(copy.deepcopy(item))
                    session.retrieved += size
                    if len(relevant) == 8:
                        break
                supplied["relevant_memory"] = relevant

                def validate_stage(value):
                    if value.get("action") in {"search", "read", "query_memory", "propose_memory"}:
                        return True, value
                    return False, validate(value)

                is_tool, value = await session.request(stage, supplied, validate_stage)
                if is_tool:
                    with span(
                        "tool",
                        tool=value.get("action"),
                        argument_keys=sorted(value),
                        body={"arguments": value},
                    ) as tool_scope:
                        last_tool = tool(value)
                        tool_scope.update(
                            result_count=len(last_tool)
                            if isinstance(last_tool, list)
                            else len(last_tool.get("items", last_tool.get("results", [])))
                        )
                        emit(
                            "tool.result",
                            result_count=len(last_tool)
                            if isinstance(last_tool, list)
                            else len(last_tool.get("items", last_tool.get("results", []))),
                            body={"result": last_tool},
                        )
                    continue
                return value

        base = {
            "translation_context": context,
            "source_language_hint": source_language,
            "source_id": source_id,
        }
        for items, before, after in baseline._batches(
            records, batch_size, max_batch_characters, context_segments
        ):
            remaining = max(
                0,
                options.max_memory_items
                - (
                    len({item["id"] for item in draft} - initial_ids) if persistent else len(merged)
                ),
            )
            analysis_data = {
                **base,
                "items": items,
                "context_before": before,
                "context_after": after,
                "corpus_index": index,
                "remaining_memory_items": remaining,
            }

            def analyze(action):
                nonlocal legacy_analysis_proposals
                if action.get("action") != "analyze" or set(action) not in (
                    {"action"},
                    {"action", "memory_candidates"},
                ):
                    _fail()
                candidates = action.get("memory_candidates", [])
                if candidates:
                    # Compatibility extraction is part of the bounded analysis stage,
                    # not an additional model-requested tool invocation.
                    legacy_analysis_proposals += 1
                    if not isinstance(candidates, list) or any(
                        not isinstance(item, dict) for item in candidates
                    ):
                        _fail("MEMORY_INVALID", "Agent 记忆条目无效")
                    propose(
                        [
                            {**item, "certainty": item.get("certainty", "inferred")}
                            for item in candidates
                        ]
                    )
                elif not isinstance(candidates, list):
                    _fail("MEMORY_INVALID", "Agent 记忆条目无效")
                return None

            await stage_request("analysis", analysis_data, analyze)
            data = {**base, "items": items, "context_before": before, "context_after": after}
            if language is not None:
                data["output_language"] = language

            def parse(value, expected, references=None):
                if references is None:
                    _validate_translation_ids(value, expected)
                    response_ids = expected
                else:
                    response_ids = _validate_repair_ids(value, expected, references)
                try:
                    output, detected = baseline._parse_output(
                        {"choices": [{"message": {"content": _encoded(value).decode("utf-8")}}]},
                        response_ids,
                    )
                except baseline.LLMTranslationError:
                    _fail()
                if language is not None and language != detected:
                    _fail()
                return {key: text for key, text in output.items() if key in expected}, detected

            result, detected = await stage_request(
                "translate", data, lambda value: parse(value, {item["id"] for item in items})
            )
            language = detected
            review_history = []
            for round_number in range(options.max_review_rounds + 1):
                review_data = {
                    **data,
                    "review_history": copy.deepcopy(review_history),
                    "output_language": language,
                    "translations": [
                        {"id": key, "translation": value} for key, value in result.items()
                    ],
                }
                review = await stage_request(
                    "review",
                    review_data,
                    lambda value: _review(value, set(result)),
                    round_number=round_number + 1,
                )
                reviews += 1
                issues_found += len(review["issues"])
                if review["passed"]:
                    suggestion_count += len(review["suggestions"])
                    suggestions.extend(
                        copy.deepcopy(review["suggestions"][: max(0, 100 - len(suggestions))])
                    )
                    break
                if round_number == options.max_review_rounds:
                    _fail("QUALITY_LIMIT", "Agent 独立检查未通过，已达到定向修复上限")
                flagged = {issue["id"] for issue in review["issues"]}
                references = {key: text for key, text in result.items() if key not in flagged}
                repair_data = {
                    **data,
                    "items": [item for item in items if item["id"] in flagged],
                    "output_language": language,
                    "issues": review["issues"],
                    "requested_ids": [item["id"] for item in items if item["id"] in flagged],
                    "current_translations": [
                        entry for entry in review_data["translations"] if entry["id"] in flagged
                    ],
                    "reference_translations": [
                        {"id": key, "translation": text} for key, text in references.items()
                    ],
                }
                fixed, _ = await stage_request(
                    "repair",
                    repair_data,
                    lambda value: parse(value, flagged, references),
                    round_number=round_number + 1,
                )
                review_history.append(
                    _review_history_entry(round_number + 1, review["issues"], fixed)
                )
                review_history = review_history[-2:]
                result.update(fixed)
                repairs += 1
            translated.update(result)
            output_bytes += sum(len(text.encode("utf-8")) for text in result.values())
            if output_bytes > MAX_TOTAL_OUTPUT_BYTES:
                _fail("RESPONSE_TOO_LARGE", "Agent 翻译结果总量超出安全大小限制")
        return AgentTranslationResult(
            translated,
            language,
            session.count,
            session.usage,
            merged,
            {
                "passed": True,
                "reviews": reviews,
                "review_rounds": reviews,
                "issues_found": issues_found,
                "suggestions": suggestions,
                "suggestion_count": suggestion_count,
                "suggestions_truncated": suggestion_count > len(suggestions),
                "repairs": repairs,
                "tool_steps": session.tool_steps,
                "retrieved_characters": session.retrieved,
                "memory_queries": memory_queries,
                "memory_proposals": memory_proposals,
                "legacy_analysis_proposals": legacy_analysis_proposals,
                "memory_items_added": len({item["id"] for item in draft} - initial_ids),
            },
            copy.deepcopy(draft) if persistent else None,
        )


async def translate(
    *,
    items,
    context,
    source_language=None,
    connection,
    api_key,
    model,
    batch_size=20,
    max_batch_characters=6000,
    context_segments=2,
    max_attempts=2,
    additional_parameters=None,
    cancel_event,
    agent_options,
    group_corpus=None,
    memory=None,
    source_id,
    knowledge_items=None,
    group_audio_ids=None,
    visibility_sequence=None,
):
    """Translate frozen current text and return only fully reviewed, evidenced results."""
    register_secrets(api_key)
    parameters = {} if additional_parameters is None else additional_parameters
    try:
        records, blanks = baseline._preflight(
            items,
            connection,
            api_key,
            model,
            source_language,
            context,
            batch_size,
            max_batch_characters,
            context_segments,
            max_attempts,
            parameters,
        )
        from ..domain.agent_translation import AgentMemory, AgentOptions

        options = AgentOptions.model_validate(agent_options)
        if not isinstance(source_id, str) or not 1 <= len(source_id) <= 128:
            raise ValueError
        if group_corpus is not None and not isinstance(group_corpus, dict):
            raise ValueError
        if memory is not None and not isinstance(memory, dict):
            raise ValueError
        if memory is not None:
            memory = AgentMemory.model_validate(memory).model_dump(mode="json")
            if len(memory["items"]) > options.max_memory_items:
                _fail("MEMORY_BUDGET_EXHAUSTED", "Agent 记忆预算不足以保留既有记忆")
    except baseline.LLMTranslationError as error:
        raise AgentTranslationError(
            error.code.removeprefix("LLM_TRANSLATION_"), str(error)
        ) from None
    except (ValueError, TypeError):
        _fail("CONFIG_INVALID", "Agent 配置或冻结输入无效")
    if cancel_event.is_set():
        raise AgentTranslationCancelled()
    token = PRIVATE_HTTP.set(True)
    work = asyncio.create_task(
        _run(
            records,
            blanks,
            context,
            source_language,
            connection,
            api_key,
            model,
            batch_size,
            max_batch_characters,
            context_segments,
            max_attempts,
            copy.deepcopy(parameters),
            options,
            copy.deepcopy(group_corpus),
            copy.deepcopy(memory),
            source_id,
            copy.deepcopy(knowledge_items),
            copy.deepcopy(group_audio_ids),
            visibility_sequence,
        )
    )
    cancelled = asyncio.create_task(cancel_event.wait())
    try:
        async with asyncio.timeout(connection.default_timeout):
            done, _ = await asyncio.wait({work, cancelled}, return_when=asyncio.FIRST_COMPLETED)
            if cancelled in done or cancel_event.is_set():
                raise AgentTranslationCancelled()
            return await work
    except (TimeoutError, httpx.TimeoutException):
        _fail("TIMEOUT", "Agent 翻译总超时；未自动重发未确认请求")
    except httpx.HTTPError:
        _fail("CONNECTION_FAILED", "Agent 连接失败；未自动重发未确认请求")
    except (AgentTranslationError, AgentTranslationCancelled, asyncio.CancelledError):
        raise
    except Exception:
        _fail("FAILED", "Agent 翻译处理失败")
    finally:
        work.cancel()
        cancelled.cancel()
        await baseline._settle(work)
        await baseline._settle(cancelled)
        PRIVATE_HTTP.reset(token)
