"""Bounded JSON agent; no external tools, partial success, or ambiguous IO replay."""

from __future__ import annotations

import asyncio
import copy
import json
from dataclasses import dataclass

import httpx

from ..domain.group_corpus import MAX_CORPUS_CHARACTERS
from ..domain.node_execution import NodeExecutionCancelled, NodeExecutionError
from . import llm_translation as baseline
from .agent_translation_protocol import (
    MAX_REQUEST_BYTES,
    MAX_RESPONSE_BYTES,
    MAX_TOTAL_OUTPUT_BYTES,
    SCHEMAS,
    SYSTEM_MESSAGE,
    TOOL_SCHEMAS,
)
from .private_http import PRIVATE_HTTP, ensure_private_http_filters


class AgentTranslationError(NodeExecutionError):
    def __init__(self, code, message):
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


def _client():
    client = httpx.AsyncClient(follow_redirects=False, trust_env=False, timeout=None)
    ensure_private_http_filters()
    return client


def _fail(code="OUTPUT_INVALID", message="Agent 返回内容不符合当前阶段协议"):
    raise AgentTranslationError(code, message)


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
    return sources, permitted, index


def _claims(value, sources, permitted, maximum):
    if not isinstance(value, list) or len(value) > maximum:
        _fail("MEMORY_INVALID", "Agent 记忆条目超限或格式无效")
    result = []
    for claim in value:
        from ..domain.agent_translation import MemoryItem

        try:
            claim = MemoryItem.model_validate(claim).model_dump(mode="json")
        except (ValueError, TypeError):
            _fail("MEMORY_INVALID", "Agent 记忆条目或证据超出协议边界")
        if (
            not isinstance(claim, dict)
            or set(claim) != {"kind", "key", "value", "evidence"}
            or claim["kind"] not in {"term", "character", "relationship", "plot"}
            or any(
                not isinstance(claim[key], str) or not claim[key].strip()
                for key in ("key", "value")
            )
            or not isinstance(claim["evidence"], list)
            or not 1 <= len(claim["evidence"]) <= 20
        ):
            _fail("MEMORY_INVALID", "Agent 记忆条目必须包含可追溯证据")
        for evidence in claim["evidence"]:
            if (
                not isinstance(evidence, dict)
                or set(evidence) != {"source_id", "segment_id", "quote"}
                or any(
                    not isinstance(evidence[key], str) or not evidence[key]
                    for key in ("source_id", "segment_id", "quote")
                )
            ):
                _fail("MEMORY_INVALID", "Agent 记忆证据无效")
            source, segment, quote = (evidence[key] for key in ("source_id", "segment_id", "quote"))
            if (
                source not in permitted
                or segment not in sources.get(source, {})
                or quote not in sources[source][segment]
            ):
                _fail("MEMORY_INVALID", "Agent 记忆证据必须匹配当前或已完成前驱文本")
        if claim not in result:
            result.append(copy.deepcopy(claim))
    return result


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
        payload = {
            "model": self.model,
            "messages": [
                {"role": "system", "content": SYSTEM_MESSAGE},
                {
                    "role": "user",
                    "content": _encoded({"stage": stage, "schema": SCHEMAS[stage], **data}).decode(
                        "utf-8"
                    ),
                },
            ],
            **self.parameters,
        }
        if len(_encoded(payload)) > MAX_REQUEST_BYTES:
            _fail("REQUEST_TOO_LARGE", "Agent 单次请求超出安全大小限制")
        for attempt in range(self.attempts):
            if self.count >= self.options.max_requests:
                _fail("BUDGET_EXHAUSTED", "Agent 请求预算耗尽；未产出部分成功结果")
            self.count += 1
            self.client.cookies.clear()
            async with self.client.stream(
                "POST",
                self.connection.base_url.rstrip("/") + "/chat/completions",
                headers={"Authorization": f"Bearer {self.api_key}"},
                json=payload,
            ) as response:
                status = response.status_code
                if not 200 <= status < 300:
                    if (status == 429 or 500 <= status <= 599) and attempt + 1 < self.attempts:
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
                return validate(_content(envelope))
            except AgentTranslationError as error:
                if (
                    error.code
                    not in {
                        "AGENT_TRANSLATION_OUTPUT_INVALID",
                        "AGENT_TRANSLATION_RESPONSE_INVALID",
                    }
                    or attempt + 1 == self.attempts
                ):
                    raise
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
    if (
        set(value) != {"passed", "issues"}
        or type(value["passed"]) is not bool
        or not isinstance(value["issues"], list)
    ):
        _fail()
    seen = set()
    for issue in value["issues"]:
        if (
            not isinstance(issue, dict)
            or set(issue) != {"id", "reason"}
            or not isinstance(issue["id"], str)
            or issue["id"] not in expected
            or issue["id"] in seen
            or not isinstance(issue["reason"], str)
            or not 1 <= len(issue["reason"].strip()) <= 2000
        ):
            _fail()
        seen.add(issue["id"])
    if value["passed"] != (not value["issues"]):
        _fail()
    return value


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
    output_bytes = sum(len(text.encode("utf-8")) for text in blanks.values())
    if output_bytes > MAX_TOTAL_OUTPUT_BYTES:
        _fail("RESPONSE_TOO_LARGE", "Agent 翻译结果总量超出安全大小限制")
    async with _client() as client:
        session = _Session(
            client, connection, api_key, model, additional_parameters, options, max_attempts
        )
        base = {
            "translation_context": context,
            "source_language_hint": source_language,
            "source_id": source_id,
            "memory": prior,
        }
        merged = prior[:]
        for items, before, after in baseline._batches(
            records, batch_size, max_batch_characters, context_segments
        ):
            remaining = max(0, options.max_memory_items - len(merged))
            analysis_base = {
                **base,
                "items": items,
                "context_before": before,
                "context_after": after,
                "corpus_index": index,
                "tools": TOOL_SCHEMAS,
                "remaining_memory_items": remaining,
                "remaining_tool_steps": options.max_tool_steps - session.tool_steps,
            }
            analysis_data = analysis_base
            while True:
                action = await session.request("analysis", analysis_data, lambda value: value)
                if action.get("action") == "analyze":
                    if set(action) != {"action", "memory_candidates"}:
                        _fail()
                    candidates = _claims(action["memory_candidates"], sources, permitted, remaining)
                    break
                tool_result = session.tool(action, sources)
                analysis_data = {
                    **analysis_base,
                    "tool_result": tool_result,
                    "remaining_tool_steps": options.max_tool_steps - session.tool_steps,
                }
            for candidate in candidates:
                if candidate not in merged:
                    merged.append(candidate)
            if len(merged) > options.max_memory_items:
                _fail("MEMORY_BUDGET_EXHAUSTED", "Agent 记忆预算不足以保留既有记忆及冲突证据")
            base["memory"] = copy.deepcopy(merged)
            data = {**base, "items": items, "context_before": before, "context_after": after}
            if language is not None:
                data["output_language"] = language

            def parse(value, expected):
                try:
                    output, detected = baseline._parse_output(
                        {"choices": [{"message": {"content": _encoded(value).decode("utf-8")}}]},
                        expected,
                    )
                except baseline.LLMTranslationError:
                    _fail()
                if language is not None and language != detected:
                    _fail()
                return output, detected

            result, detected = await session.request(
                "translate", data, lambda value: parse(value, {item["id"] for item in items})
            )
            language = detected
            for round_number in range(options.max_review_rounds + 1):
                review_data = {
                    **data,
                    "output_language": language,
                    "translations": [
                        {"id": key, "translation": value} for key, value in result.items()
                    ],
                }
                review = await session.request(
                    "review", review_data, lambda value: _review(value, set(result))
                )
                reviews += 1
                issues_found += len(review["issues"])
                if review["passed"]:
                    break
                if round_number == options.max_review_rounds:
                    _fail("QUALITY_LIMIT", "Agent 独立检查未通过，已达到定向修复上限")
                flagged = {issue["id"] for issue in review["issues"]}
                repair_data = {
                    **data,
                    "items": [item for item in items if item["id"] in flagged],
                    "output_language": language,
                    "issues": review["issues"],
                    "current_translations": review_data["translations"],
                }
                fixed, _ = await session.request(
                    "repair", repair_data, lambda value: parse(value, flagged)
                )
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
                "repairs": repairs,
                "tool_steps": session.tool_steps,
                "retrieved_characters": session.retrieved,
            },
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
):
    """Translate frozen current text and return only fully reviewed, evidenced results."""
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
