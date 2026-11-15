"""Adapter event integration; synthetic HTTP, no external services or credentials."""

import asyncio
import json
from types import SimpleNamespace

import httpx
import pytest
from app.adapters import llm_translation as llm
from app.application.execution_logging import bind_run
from app.domain.execution_logs import ExecutionLogPolicy
from app.domain.inline_connection import InlineConnection
from app.storage.execution_log_store import RunLogWriter

KEY = "sk-FAKE-TRACE-SECRET"


def writer_at(path, content=False):
    path.mkdir(exist_ok=True)
    run = SimpleNamespace(
        status="running",
        project_id="p",
        audio_id="a",
        id="r",
        batch_id=None,
        batch_source_sequence=None,
        batch_item_sequence=None,
        execution_log_policy=ExecutionLogPolicy(content_enabled=content),
    )
    projects = SimpleNamespace(workflow_run_dir=lambda *args: path)
    return RunLogWriter(projects, run)


def records(writer):
    return [
        json.loads(line)
        for path in sorted(writer.root().glob("*.jsonl"))
        for line in path.read_text(encoding="utf-8").splitlines()
    ]


async def translate(cancel=None, **changes):
    args = dict(
        items=[{"id": "s", "text": "private source"}],
        context="Translate",
        connection=InlineConnection(
            provider_type="llm_translation",
            base_url="https://example.invalid/v1",
            default_timeout=3,
        ),
        api_key=KEY,
        model="custom-model",
        cancel_event=cancel or asyncio.Event(),
    )
    args.update(changes)
    return await llm.translate(**args)


@pytest.mark.asyncio
@pytest.mark.parametrize("content", [False, True])
async def test_retry_usage_and_natural_text_secret(monkeypatch, tmp_path, content):
    calls = []

    async def handle(request):
        calls.append(request)
        return httpx.Response(
            200,
            json={
                "id": "safe-request-id",
                "usage": {"total_tokens": 13},
                "choices": [
                    {
                        "message": {
                            "content": "invalid JSON echoed "
                            + KEY
                            + " https://signed.invalid/file?signature=hidden"
                        }
                    }
                ],
            },
        )

    monkeypatch.setattr(
        llm, "_client", lambda: httpx.AsyncClient(transport=httpx.MockTransport(handle))
    )
    writer = writer_at(tmp_path / "run", content)
    with bind_run(writer):
        with pytest.raises(llm.LLMTranslationError):
            await translate(max_attempts=2, additional_parameters={"temperature": 0.25})
    events = records(writer)
    starts = [e for e in events if e["event"] == "request.started"]
    finishes = [e for e in events if e["event"] == "request.finished"]
    assert len(calls) == len(starts) == len(finishes) == 2
    assert [e["attempt"] for e in starts] == [1, 2]
    assert all(e["data"]["model"] == "custom-model" for e in starts)
    if content:
        assert all(
            e["body"]["model"] == "custom-model" and e["body"]["temperature"] == 0.25
            for e in starts
        )
    assert (
        len(
            [
                e
                for e in events
                if e["event"] == "request.response"
                and e["data"].get("usage") == {"total_tokens": 13}
            ]
        )
        == 2
    )
    encoded = json.dumps(events)
    assert KEY not in encoded and "signature=hidden" not in encoded
    assert all("body" not in e for e in events) if not content else "invalid JSON echoed" in encoded
    headers = [event for event in events if event["event"] == "request.headers"]
    responses = [event for event in events if event["event"] == "request.response"]
    assert len(headers) == len(responses) == 2
    assert [event["call_id"] for event in headers] == [event["call_id"] for event in responses]
    assert starts[0]["call_id"] == finishes[0]["call_id"]
    assert all(e["data"]["outcome"] == "failed" for e in finishes)
    assert all(e["data"]["http_status"] == 200 for e in finishes)
    assert all(e["data"]["usage"] == {"total_tokens": 13} for e in finishes)
    assert all(e["data"]["upstream_request_id"] == "safe-request-id" for e in finishes)


@pytest.mark.asyncio
async def test_cancel_keeps_started_and_finished(monkeypatch, tmp_path):
    reached = asyncio.Event()
    cleaned = asyncio.Event()

    async def handle(request):
        reached.set()
        try:
            await asyncio.Future()
        finally:
            cleaned.set()

    monkeypatch.setattr(
        llm, "_client", lambda: httpx.AsyncClient(transport=httpx.MockTransport(handle))
    )
    writer = writer_at(tmp_path / "run")
    cancel = asyncio.Event()
    with bind_run(writer):
        task = asyncio.create_task(translate(cancel))
        await reached.wait()
        cancel.set()
        with pytest.raises(llm.LLMTranslationCancelled):
            await task
    assert cleaned.is_set()
    events = records(writer)
    assert [e["event"] for e in events] == ["request.started", "request.finished"]
    assert events[-1]["data"]["outcome"] == "cancelled"
    assert events[-1]["data"]["error_type"] == "CancelledError"


@pytest.mark.asyncio
async def test_real_http_cancel_closes_socket(monkeypatch, tmp_path):
    reached, closed = asyncio.Event(), asyncio.Event()

    async def handle(reader, writer):
        try:
            await reader.readuntil(b"\r\n\r\n")
            reached.set()
            while await reader.read(65536):
                pass
            closed.set()
        finally:
            writer.close()
            await writer.wait_closed()

    server = await asyncio.start_server(handle, "127.0.0.1", 0)
    port = server.sockets[0].getsockname()[1]
    monkeypatch.setattr(llm, "_client", lambda: httpx.AsyncClient(trust_env=False, timeout=None))
    writer = writer_at(tmp_path / "real")
    cancel = asyncio.Event()
    try:
        with bind_run(writer):
            task = asyncio.create_task(
                translate(
                    cancel,
                    connection=InlineConnection(
                        provider_type="llm_translation",
                        base_url=f"http://127.0.0.1:{port}/v1",
                        default_timeout=3,
                    ),
                )
            )
            await asyncio.wait_for(reached.wait(), 2)
            cancel.set()
            with pytest.raises(llm.LLMTranslationCancelled):
                await task
        await asyncio.wait_for(closed.wait(), 2)
        assert records(writer)[-1]["data"]["outcome"] == "cancelled"
    finally:
        server.close()
        await server.wait_closed()


@pytest.mark.asyncio
async def test_agent_stages_tools_and_repair_remain_linked(monkeypatch, tmp_path):
    from app.adapters import agent_translation as agent
    from app.domain.agent_translation import AgentOptions

    calls = []

    def handle(request):
        data = json.loads(json.loads(request.content)["messages"][1]["content"])
        stage = data["stage"]
        calls.append(stage)
        if len(calls) == 1:
            value = {"action": "search", "query": "source", "limit": 2}
        elif stage == "analysis":
            value = {"action": "analyze"}
        elif stage == "review":
            prior_reviews = calls.count("review")
            value = {
                "passed": prior_reviews > 1,
                "issues": []
                if prior_reviews > 1
                else [{"id": "s", "reason": "repair needed", "category": "meaning"}],
            }
        else:
            value = {"language": "en", "translations": [{"id": "s", "translation": "fixed " + KEY}]}
        return httpx.Response(
            200,
            json={
                "choices": [{"message": {"content": json.dumps(value)}}],
                "usage": {"total_tokens": 2},
            },
        )

    monkeypatch.setattr(
        agent, "_client", lambda: httpx.AsyncClient(transport=httpx.MockTransport(handle))
    )
    writer = writer_at(tmp_path / "agent", True)
    with bind_run(writer):
        result = await agent.translate(
            items=[{"id": "s", "text": "source"}],
            context="Translate",
            connection=InlineConnection(
                provider_type="llm_translation",
                base_url="https://example.invalid/v1",
                default_timeout=3,
            ),
            api_key=KEY,
            model="custom",
            cancel_event=asyncio.Event(),
            agent_options=AgentOptions(),
            source_id="a",
        )
    assert result.request_count == len(calls) == 6
    events = records(writer)
    assert all(
        event["data"]["model"] == "custom" and event["body"]["model"] == "custom"
        for event in events
        if event["event"] == "request.started"
    )
    stages = {e["call_id"]: e for e in events if e["event"] == "stage.started"}
    assert [e["stage"] for e in stages.values()] == [
        "analysis",
        "translate",
        "review",
        "repair",
        "review",
    ]
    assert all(
        e["parent_call_id"] in stages
        for e in events
        if e["event"] in {"request.started", "tool.started"}
    )
    assert len([e for e in events if e["event"] == "tool.finished"]) == 1
    assert len([e for e in events if e["event"] == "repair.completed"]) == 1
    assert KEY not in json.dumps(events)
    for event in events:
        if event["event"] in {"review.completed", "repair.completed"}:
            assert event["call_id"] in stages
            assert event["stage"] == stages[event["call_id"]]["stage"]
            assert event["parent_call_id"] == stages[event["call_id"]]["parent_call_id"]


@pytest.mark.asyncio
async def test_http_retry_finish_reports_failed_then_completed(monkeypatch, tmp_path):
    calls = []

    def handle(request):
        calls.append(request)
        if len(calls) == 1:
            return httpx.Response(429, headers={"Retry-After": "0"})
        content = {"language": "en", "translations": [{"id": "s", "translation": "ok"}]}
        return httpx.Response(
            200, json={"choices": [{"message": {"content": json.dumps(content)}}]}
        )

    monkeypatch.setattr(
        llm, "_client", lambda: httpx.AsyncClient(transport=httpx.MockTransport(handle))
    )
    writer = writer_at(tmp_path / "retry")
    with bind_run(writer):
        await translate(max_attempts=2)
    finishes = [event for event in records(writer) if event["event"] == "request.finished"]
    assert [event["data"]["outcome"] for event in finishes] == ["failed", "completed"]
    assert [event["data"]["http_status"] for event in finishes] == [429, 200]
    assert len(calls) == 2
