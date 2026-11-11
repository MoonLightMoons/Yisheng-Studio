"""Mock HTTP only: bounded agent loops, provenance and resource cleanup."""

import asyncio
import json
import logging

import httpx
import pytest
from app.adapters import agent_translation as agent
from app.domain.agent_translation import AgentOptions, new_memory
from app.domain.inline_connection import InlineConnection

KEY = "sk-PRIVATE-FAKE"


class Wire:
    def __init__(self, monkeypatch, respond=None):
        self.calls = []
        self.clients = []
        self.respond = respond
        self.reached = asyncio.Event()
        self.release = asyncio.Event()
        self.block = False
        self.closed = False
        self.io_error = False

        def client():
            result = httpx.AsyncClient(
                transport=httpx.MockTransport(self.handle),
                trust_env=False,
                follow_redirects=False,
                timeout=None,
            )
            self.clients.append(result)
            return result

        monkeypatch.setattr(agent, "_client", client)

    async def handle(self, request):
        assert request.headers["authorization"] == "Bearer " + KEY
        body = json.loads(request.content)
        assert "tools" not in body
        data = json.loads(body["messages"][1]["content"])
        self.calls.append(data)
        self.reached.set()
        try:
            if self.block:
                await self.release.wait()
            if self.io_error:
                raise httpx.ReadError("PRIVATE IO " + KEY)
            if self.respond:
                result = self.respond(data)
                if isinstance(result, httpx.Response):
                    return result
            elif data["stage"] == "analysis":
                result = {"action": "analyze", "memory_candidates": []}
            elif data["stage"] == "review":
                result = {"passed": True, "issues": []}
            else:
                result = translations(data)
            return httpx.Response(
                200,
                json={
                    "choices": [
                        {"message": {"content": json.dumps(result)}, "finish_reason": "stop"}
                    ],
                    "usage": {"total_tokens": 7},
                },
            )
        finally:
            self.closed = True


def translations(data):
    return {
        "language": "zh",
        "translations": [
            {"id": item["id"], "translation": "译" + item["text"]} for item in data["items"]
        ],
    }


async def run(**changes):
    arguments = dict(
        items=[{"id": "a", "text": "Alice is Bob's sister"}],
        context="翻译成中文",
        source_id="audio",
        connection=InlineConnection(
            provider_type="llm_translation",
            base_url="https://example.invalid/v1",
            default_timeout=5,
        ),
        api_key=KEY,
        model="a-new-custom-model-2099",
        cancel_event=asyncio.Event(),
        agent_options=AgentOptions(),
    )
    arguments.update(changes)
    return await agent.translate(**arguments)


@pytest.mark.asyncio
async def test_happy_path_new_model_and_independent_review(monkeypatch):
    wire = Wire(monkeypatch)
    result = await run()
    assert result.translations == {"a": "译Alice is Bob's sister"}
    assert [call["stage"] for call in wire.calls] == ["analysis", "translate", "review"]
    assert result.request_count == 3 and result.usage == {"total_tokens": 21}
    assert result.review_summary["passed"]
    assert all(client.is_closed for client in wire.clients)


@pytest.mark.asyncio
async def test_only_flagged_segments_repaired(monkeypatch):
    reviews = 0

    def respond(data):
        nonlocal reviews
        if data["stage"] == "analysis":
            return {"action": "analyze", "memory_candidates": []}
        if data["stage"] == "review":
            reviews += 1
            return {
                "passed": reviews > 1,
                "issues": [] if reviews > 1 else [{"id": "b", "reason": "称谓错误"}],
            }
        return translations(data)

    wire = Wire(monkeypatch, respond)
    result = await run(items=[{"id": "a", "text": "Alice"}, {"id": "b", "text": "Brother"}])
    repair = next(call for call in wire.calls if call["stage"] == "repair")
    assert repair["items"] == [{"id": "b", "text": "Brother"}]
    assert result.review_summary["repairs"] == 1
    assert len(result.translations) == 2


def claim(value="妹妹", source="audio", quote="sister"):
    return {
        "kind": "relationship",
        "key": "Alice/Bob",
        "value": value,
        "evidence": [{"source_id": source, "segment_id": "a", "quote": quote}],
    }


@pytest.mark.asyncio
async def test_evidence_and_conflict_retained(monkeypatch):
    def respond(data):
        if data["stage"] == "analysis":
            return {"action": "analyze", "memory_candidates": [claim()]}
        if data["stage"] == "review":
            return {"passed": True, "issues": []}
        return translations(data)

    Wire(monkeypatch, respond)
    previous = claim("姐姐")
    result = await run(memory=new_memory([previous]))
    assert [entry["value"] for entry in result.memory_candidates] == ["姐姐", "妹妹"]


@pytest.mark.asyncio
@pytest.mark.parametrize("candidate", [claim(quote="not in source"), claim(source="future")])
async def test_fabricated_or_future_evidence_rejected(monkeypatch, candidate):
    Wire(monkeypatch, lambda data: {"action": "analyze", "memory_candidates": [candidate]})
    with pytest.raises(agent.AgentTranslationError, match="证据") as exc:
        await run()
    assert exc.value.code == "AGENT_TRANSLATION_MEMORY_INVALID"


@pytest.mark.asyncio
async def test_local_tool_search_then_analysis(monkeypatch):
    analyses = 0

    def respond(data):
        nonlocal analyses
        if data["stage"] == "analysis":
            analyses += 1
            if analyses == 1:
                return {"action": "search", "query": "sister", "limit": 2}
            assert data["tool_result"][0]["segment_id"] == "a"
            return {"action": "analyze", "memory_candidates": [claim()]}
        if data["stage"] == "review":
            return {"passed": True, "issues": []}
        return translations(data)

    wire = Wire(monkeypatch, respond)
    result = await run()
    assert result.review_summary["tool_steps"] == 1
    assert len(wire.calls) == 4


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "options", [AgentOptions(max_tool_steps=0), AgentOptions(max_retrieval_characters=1)]
)
async def test_tool_budgets(monkeypatch, options):
    wire = Wire(
        monkeypatch, lambda data: {"action": "read", "source_id": "audio", "segment_ids": ["a"]}
    )
    with pytest.raises(agent.AgentTranslationError) as exc:
        await run(agent_options=options)
    assert exc.value.code == "AGENT_TRANSLATION_TOOL_BUDGET_EXHAUSTED"
    assert len(wire.calls) == 1


@pytest.mark.asyncio
async def test_quality_and_request_limits(monkeypatch):
    def respond(data):
        if data["stage"] == "analysis":
            return {"action": "analyze", "memory_candidates": []}
        if data["stage"] == "review":
            return {"passed": False, "issues": [{"id": "a", "reason": "bad"}]}
        return translations(data)

    wire = Wire(monkeypatch, respond)
    with pytest.raises(agent.AgentTranslationError) as exc:
        await run(agent_options=AgentOptions(max_review_rounds=1))
    assert exc.value.code == "AGENT_TRANSLATION_QUALITY_LIMIT"
    assert len(wire.calls) == 5
    wire.calls.clear()
    with pytest.raises(agent.AgentTranslationError) as exc:
        await run(agent_options=AgentOptions(max_requests=3))
    assert exc.value.code == "AGENT_TRANSLATION_BUDGET_EXHAUSTED"
    assert len(wire.calls) == 3


@pytest.mark.asyncio
async def test_cancel_joins_real_work(monkeypatch):
    wire = Wire(monkeypatch)
    wire.block = True
    event = asyncio.Event()
    task = asyncio.create_task(run(cancel_event=event))
    await wire.reached.wait()
    event.set()
    with pytest.raises(agent.AgentTranslationCancelled):
        await task
    assert wire.closed and all(client.is_closed for client in wire.clients)


@pytest.mark.asyncio
async def test_timeout_and_io_error_safe_no_replay(monkeypatch, caplog):
    wire = Wire(monkeypatch)
    wire.io_error = True
    caplog.set_level(logging.DEBUG)
    with pytest.raises(agent.AgentTranslationError) as exc:
        await run()
    assert exc.value.code == "AGENT_TRANSLATION_CONNECTION_FAILED"
    assert KEY not in str(exc.value) and KEY not in caplog.text
    assert len(wire.calls) == 1
    wire.io_error = False
    wire.block = True
    connection = InlineConnection(
        provider_type="llm_translation", base_url="https://example.invalid/v1", default_timeout=1
    )
    with pytest.raises(agent.AgentTranslationError) as exc:
        await run(connection=connection)
    assert exc.value.code == "AGENT_TRANSLATION_TIMEOUT"
    assert wire.closed and all(client.is_closed for client in wire.clients)


@pytest.mark.asyncio
async def test_explicit_retry_counted_and_bounded(monkeypatch):
    wire = Wire(monkeypatch, lambda data: httpx.Response(429, headers={"Retry-After": "0"}))
    with pytest.raises(agent.AgentTranslationError) as exc:
        await run(max_attempts=5, agent_options=AgentOptions(max_requests=3))
    assert exc.value.code == "AGENT_TRANSLATION_BUDGET_EXHAUSTED"
    assert len(wire.calls) == 3


@pytest.mark.asyncio
async def test_every_batch_analyzed_with_incremental_memory(monkeypatch):
    def respond(data):
        if data["stage"] == "analysis":
            if data["items"][0]["id"] == "a":
                candidate = {
                    "kind": "term",
                    "key": "Moon",
                    "value": "月宫",
                    "evidence": [{"source_id": "audio", "segment_id": "a", "quote": "Moon"}],
                }
            else:
                assert data["memory_summary"]["visible_count"] >= 1
                candidate = {
                    "kind": "relationship",
                    "key": "Eve/Dan",
                    "value": "Eve是Dan姐姐",
                    "evidence": [{"source_id": "audio", "segment_id": "b", "quote": "sister"}],
                }
            return {"action": "analyze", "memory_candidates": [candidate]}
        if data["stage"] == "review":
            return {"passed": True, "issues": []}
        assert data["memory_summary"]["visible_count"] >= 1
        return translations(data)

    wire = Wire(monkeypatch, respond)
    result = await run(
        items=[{"id": "a", "text": "Moon"}, {"id": "b", "text": "Eve is Dan's sister"}],
        batch_size=1,
    )
    assert len(result.memory_candidates) == 2
    assert result.memory_candidates[1]["kind"] == "relationship"
    assert [call["stage"] for call in wire.calls] == ["analysis", "translate", "review"] * 2


@pytest.mark.asyncio
async def test_zero_remaining_memory_prompts_empty_candidates(monkeypatch):
    def respond(data):
        if data["stage"] == "analysis":
            assert data["remaining_memory_items"] == 0
            return {"action": "analyze", "memory_candidates": []}
        if data["stage"] == "review":
            return {"passed": True, "issues": []}
        return translations(data)

    Wire(monkeypatch, respond)
    result = await run(agent_options=AgentOptions(max_memory_items=0))
    assert result.memory_candidates == []


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "key,value,quote",
    [("x" * 201, "ok", "sister"), ("ok", "x" * 2001, "sister"), ("ok", "ok", "s" * 2001)],
)
async def test_memory_domain_bounds_checked_before_success(monkeypatch, key, value, quote):
    candidate = claim(value=value, quote=quote)
    candidate["key"] = key
    Wire(monkeypatch, lambda data: {"action": "analyze", "memory_candidates": [candidate]})
    with pytest.raises(agent.AgentTranslationError) as exc:
        await run()
    assert exc.value.code == "AGENT_TRANSLATION_MEMORY_INVALID"


@pytest.mark.asyncio
async def test_future_cannot_be_read_or_prove_new_memory(monkeypatch):
    corpus = {
        "members": [
            {"audio_id": "audio", "sequence": 0, "run_id": "current", "segments": []},
            {
                "audio_id": "future",
                "sequence": 1,
                "run_id": "done",
                "segments": [{"id": "a", "text": "sister"}],
            },
        ]
    }
    calls = 0

    def respond(data):
        nonlocal calls
        calls += 1
        if calls == 1:
            assert all(entry["source_id"] != "future" for entry in data["corpus_index"])
            return {"action": "read", "source_id": "future", "segment_ids": ["a"]}
        assert data["tool_result"][0]["text"] == "sister"
        return {"action": "analyze", "memory_candidates": [claim(source="future")]}

    Wire(monkeypatch, respond)
    with pytest.raises(agent.AgentTranslationError) as exc:
        await run(group_corpus=corpus)
    assert exc.value.code == "AGENT_TRANSLATION_TOOL_INVALID"


@pytest.mark.asyncio
async def test_private_transport_diagnostics_are_filtered(monkeypatch, caplog):
    def respond(data):
        for name in ("httpx", "httpcore.connection", "httpcore.http11"):
            logging.getLogger(name).debug("transport private %s %s", KEY, "PRIVATE-TEXT")
        if data["stage"] == "analysis":
            return {"action": "analyze", "memory_candidates": []}
        if data["stage"] == "review":
            return {"passed": True, "issues": []}
        return translations(data)

    Wire(monkeypatch, respond)
    caplog.set_level(logging.DEBUG)
    await run()
    assert KEY not in caplog.text and "PRIVATE-TEXT" not in caplog.text


@pytest.mark.asyncio
async def test_preflight_error_safe_and_before_network(monkeypatch):
    wire = Wire(monkeypatch)
    with pytest.raises(agent.AgentTranslationError) as exc:
        await run(additional_parameters={"headers": {"Authorization": KEY}})
    assert exc.value.code == "AGENT_TRANSLATION_CONFIG_INVALID"
    assert KEY not in str(exc.value) and wire.calls == []


@pytest.mark.asyncio
async def test_request_and_response_byte_limits(monkeypatch):
    wire = Wire(monkeypatch)
    monkeypatch.setattr(agent, "MAX_REQUEST_BYTES", 1)
    with pytest.raises(agent.AgentTranslationError) as exc:
        await run()
    assert exc.value.code == "AGENT_TRANSLATION_REQUEST_TOO_LARGE"
    assert not wire.calls
    monkeypatch.setattr(agent, "MAX_REQUEST_BYTES", 512 * 1024)
    monkeypatch.setattr(agent, "MAX_RESPONSE_BYTES", 1)
    with pytest.raises(agent.AgentTranslationError) as exc:
        await run()
    assert exc.value.code == "AGENT_TRANSLATION_RESPONSE_TOO_LARGE"
    assert all(client.is_closed for client in wire.clients)


@pytest.mark.asyncio
async def test_completed_predecessor_can_prove_relationship(monkeypatch):
    prior = claim(source="previous")

    def respond(data):
        if data["stage"] == "analysis":
            assert data["corpus_index"][0]["evidence_allowed"]
            return {"action": "analyze", "memory_candidates": [prior]}
        if data["stage"] == "review":
            return {"passed": True, "issues": []}
        return translations(data)

    Wire(monkeypatch, respond)
    corpus = {
        "members": [
            {
                "audio_id": "previous",
                "sequence": 1,
                "run_id": "done",
                "segments": [{"id": "a", "text": "sister"}],
            },
            {"audio_id": "audio", "sequence": 2, "run_id": "current", "segments": []},
        ]
    }
    result = await run(group_corpus=corpus)
    assert result.memory_candidates == [prior]


@pytest.mark.asyncio
async def test_tools_available_in_every_stage_and_draft_is_queryable(monkeypatch):
    calls = {}
    reviews = 0
    proposal = claim()
    proposal["certainty"] = "inferred"
    proposal["supersedes"] = []

    def respond(data):
        nonlocal reviews
        stage = data["stage"]
        calls[stage] = calls.get(stage, 0) + 1
        if calls[stage] == 1:
            if stage == "analysis":
                return {"action": "propose_memory", "proposals": [proposal]}
            return {
                "action": "query_memory",
                "query": "Alice",
                "kinds": ["relationship"],
                "limit": 1,
            }
        if stage == "analysis":
            assert data["tool_result"]["results"][0]["status"] == "added"
            return {"action": "analyze"}
        assert data["tool_result"]["items"][0]["certainty"] == "inferred"
        assert "memory" not in data
        if stage == "review":
            reviews += 1
            return {
                "passed": reviews > 1,
                "issues": [] if reviews > 1 else [{"id": "a", "reason": "fix"}],
            }
        return translations(data)

    Wire(monkeypatch, respond)
    result = await run(
        knowledge_items=[],
        group_audio_ids=["audio"],
        visibility_sequence=1,
        agent_options=AgentOptions(max_tool_steps=8),
    )
    assert result.review_summary["tool_steps"] == 4
    assert len(result.knowledge_items) == 1
    assert result.knowledge_items[0]["certainty"] == "inferred"


@pytest.mark.asyncio
async def test_duplicate_proposals_are_idempotent_and_conflicts_preserved(monkeypatch):
    count = 0
    ids = []

    def respond(data):
        nonlocal count
        if data["stage"] == "analysis":
            count += 1
            if count <= 3:
                if count > 1:
                    ids.append(data["tool_result"]["results"][0])
                return {
                    "action": "propose_memory",
                    "proposals": [
                        {
                            **claim(value="sister" if count <= 2 else "brother"),
                            "certainty": "inferred",
                        }
                    ],
                }
            ids.append(data["tool_result"]["results"][0])
            return {"action": "analyze"}
        if data["stage"] == "review":
            return {"passed": True, "issues": []}
        return translations(data)

    Wire(monkeypatch, respond)
    result = await run(
        knowledge_items=[],
        group_audio_ids=["audio"],
        visibility_sequence=1,
        agent_options=AgentOptions(max_tool_steps=3, max_memory_items=2),
    )
    assert len(result.knowledge_items) == 2
    assert ids[0]["id"] == ids[1]["id"]
    assert [item["status"] for item in ids] == ["added", "existing", "conflict"]
    assert ids[2]["conflicts_with"] == [ids[0]["id"]]


@pytest.mark.asyncio
async def test_invalid_proposal_batch_leaves_inputs_unchanged(monkeypatch):
    import copy

    from app.domain.knowledge import propose_items

    seed = propose_items([], [claim()], {"audio": {"a": "sister"}}, ["audio"], 1)
    before = copy.deepcopy(seed)
    proposals = [
        {**claim(value="valid addition"), "certainty": "inferred"},
        {**claim(value="bad", quote="invented"), "certainty": "inferred"},
    ]
    Wire(monkeypatch, lambda data: {"action": "propose_memory", "proposals": proposals})
    with pytest.raises(agent.AgentTranslationError) as error:
        await run(knowledge_items=seed, group_audio_ids=["audio"], visibility_sequence=1)
    assert error.value.code == "AGENT_TRANSLATION_MEMORY_INVALID"
    assert seed == before


@pytest.mark.asyncio
async def test_future_knowledge_is_preserved_but_never_exposed(monkeypatch):
    from app.domain.knowledge import propose_items

    hidden = propose_items(
        [],
        [claim(source="future", value="SECRET")],
        {"future": {"a": "sister"}},
        ["audio", "future"],
        2,
    )
    queried = False

    def respond(data):
        nonlocal queried
        assert "SECRET" not in json.dumps(data)
        if data["stage"] == "analysis" and not queried:
            queried = True
            return {
                "action": "query_memory",
                "query": "Alice",
                "kinds": ["relationship"],
                "limit": 1,
            }
        if data["stage"] == "analysis":
            assert data["tool_result"]["items"] == []
            return {"action": "analyze"}
        if data["stage"] == "review":
            return {"passed": True, "issues": []}
        return translations(data)

    Wire(monkeypatch, respond)
    result = await run(
        knowledge_items=hidden, group_audio_ids=["audio", "future"], visibility_sequence=1
    )
    assert result.knowledge_items == hidden


@pytest.mark.asyncio
async def test_trusted_historical_knowledge_query_and_revision(monkeypatch):
    from app.domain.knowledge import propose_items

    old = propose_items([], [claim(source="old")], {"old": {"a": "sister"}}, ["old", "audio"], 1)
    count = 0

    def respond(data):
        nonlocal count
        if data["stage"] == "analysis":
            count += 1
            if count == 1:
                return {
                    "action": "query_memory",
                    "query": "Alice",
                    "kinds": ["relationship"],
                    "limit": 2,
                }
            if count == 2:
                assert data["tool_result"]["items"][0]["id"] == old[0]["id"]
                revised = claim(value="updated")
                revised["supersedes"] = [old[0]["id"]]
                revised["certainty"] = "inferred"
                return {"action": "propose_memory", "proposals": [revised]}
            return {"action": "analyze"}
        if data["stage"] == "review":
            return {"passed": True, "issues": []}
        return translations(data)

    Wire(monkeypatch, respond)
    result = await run(knowledge_items=old, group_audio_ids=["old", "audio"], visibility_sequence=2)
    assert result.knowledge_items[1]["supersedes"] == [old[0]["id"]]
    assert old == result.knowledge_items[:1]


@pytest.mark.asyncio
async def test_query_character_budget_and_request_budget_are_distinct(monkeypatch):
    Wire(
        monkeypatch,
        lambda data: {
            "action": "query_memory",
            "query": "Alice",
            "kinds": ["relationship"],
            "limit": 1,
        },
    )
    with pytest.raises(agent.AgentTranslationError) as error:
        await run(agent_options=AgentOptions(max_tool_steps=8, max_requests=3))
    assert error.value.code == "AGENT_TRANSLATION_BUDGET_EXHAUSTED"
    with pytest.raises(agent.AgentTranslationError) as error:
        await run(agent_options=AgentOptions(max_retrieval_characters=0))
    assert error.value.code == "AGENT_TRANSLATION_TOOL_BUDGET_EXHAUSTED"


@pytest.mark.asyncio
async def test_large_baseline_and_full_legacy_projection_can_keep_learning(monkeypatch):
    from app.domain.knowledge import propose_items

    proposals = [{**claim(value=str(index)), "key": f"historical-{index}"} for index in range(150)]
    baseline = propose_items([], proposals, {"audio": {"a": "sister"}}, ["audio"], 1)
    legacy = [
        {key: item[key] for key in ("kind", "key", "value", "evidence")} for item in baseline[:100]
    ]

    def respond(data):
        assert "historical-149" not in json.dumps(data)
        if data["stage"] == "analysis":
            return {"action": "analyze", "memory_candidates": [claim(value="new")]}
        if data["stage"] == "review":
            return {"passed": True, "issues": []}
        return translations(data)

    Wire(monkeypatch, respond)
    result = await run(
        knowledge_items=baseline,
        memory=new_memory(legacy),
        group_audio_ids=["audio"],
        visibility_sequence=1,
    )
    assert len(result.knowledge_items) == 151
    assert len(result.memory_candidates) == 100
    assert result.memory_candidates[-1]["value"] == "new"
    assert result.review_summary["memory_items_added"] == 1


@pytest.mark.asyncio
async def test_real_http_cancel_closes_socket_and_joins_client():
    reached, closed = asyncio.Event(), asyncio.Event()
    handlers = set()

    async def handle(reader, writer):
        task = asyncio.current_task()
        handlers.add(task)
        try:
            await reader.readuntil(b"\r\n\r\n")
            reached.set()
            while await reader.read(65536):
                pass
        finally:
            writer.close()
            await writer.wait_closed()
            closed.set()
            handlers.discard(task)

    server = await asyncio.start_server(handle, "127.0.0.1", 0)
    event = asyncio.Event()
    connection = InlineConnection(
        provider_type="llm_translation",
        base_url=f"http://127.0.0.1:{server.sockets[0].getsockname()[1]}/v1",
        default_timeout=5,
    )
    task = asyncio.create_task(run(connection=connection, cancel_event=event))
    try:
        await asyncio.wait_for(reached.wait(), 2)
        event.set()
        with pytest.raises(agent.AgentTranslationCancelled):
            await task
        await asyncio.wait_for(closed.wait(), 2)
    finally:
        event.set()
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)
        server.close()
        await server.wait_closed()
        for handler in list(handlers):
            handler.cancel()
        await asyncio.gather(*handlers, return_exceptions=True)


@pytest.mark.asyncio
async def test_revision_metadata_excludes_resolved_conflicts(monkeypatch):
    from app.domain.knowledge import propose_items

    baseline = propose_items([], [claim()], {"audio": {"a": "sister"}}, ["audio"], 1)
    step = 0

    def respond(data):
        nonlocal step
        if data["stage"] == "analysis":
            step += 1
            if step == 1:
                revised = {
                    **claim(value="corrected"),
                    "certainty": "inferred",
                    "supersedes": [baseline[0]["id"]],
                }
                return {"action": "propose_memory", "proposals": [revised]}
            if step == 2:
                assert data["tool_result"]["results"][0]["status"] == "added"
                assert data["tool_result"]["results"][0]["conflicts_with"] == []
                return {
                    "action": "query_memory",
                    "query": "Alice",
                    "kinds": ["relationship"],
                    "limit": 2,
                }
            items = data["tool_result"]["items"]
            assert all(item["conflicts_with"] == [] for item in items)
            assert items[0]["superseded_by"] == [items[1]["id"]]
            assert items[1]["supersedes"] == [items[0]["id"]]
            return {"action": "analyze"}
        if data["stage"] == "review":
            return {"passed": True, "issues": []}
        return translations(data)

    Wire(monkeypatch, respond)
    await run(knowledge_items=baseline, group_audio_ids=["audio"], visibility_sequence=1)


@pytest.mark.asyncio
async def test_automatic_relevance_also_strips_future_reference_ids(monkeypatch):
    from app.domain.agent_translation import packet_digest
    from app.domain.knowledge import propose_items

    hidden = propose_items(
        [],
        [{**claim(source="future"), "kind": "term", "key": "Alice", "value": "FUTURE"}],
        {"future": {"a": "sister"}},
        ["audio", "future"],
        2,
    )[0]
    body = {
        **claim(),
        "kind": "term",
        "key": "Alice",
        "certainty": "inferred",
        "supersedes": [hidden["id"]],
    }
    # This inconsistent packet is rejected by runtime graph validation. The engine
    # still prevents its hidden references from escaping through automatic context.
    visible = {**body, "id": "kbi_" + packet_digest(body), "visibility_sequence": 1}

    def respond(data):
        assert hidden["id"] not in json.dumps(data)
        assert "FUTURE" not in json.dumps(data)
        assert data["relevant_memory"][0]["supersedes"] == []
        assert data["relevant_memory"][0]["superseded_by"] == []
        if data["stage"] == "analysis":
            return {"action": "analyze"}
        if data["stage"] == "review":
            return {"passed": True, "issues": []}
        return translations(data)

    Wire(monkeypatch, respond)
    result = await run(
        knowledge_items=[visible, hidden],
        group_audio_ids=["audio", "future"],
        visibility_sequence=1,
    )
    assert result.knowledge_items == [visible, hidden]


@pytest.mark.asyncio
async def test_legacy_analysis_extraction_is_bounded_stage_work_not_tool(monkeypatch):
    def respond(data):
        assert data["remaining_tool_steps"] == 0
        if data["stage"] == "analysis":
            return {"action": "analyze", "memory_candidates": [claim()]}
        if data["stage"] == "review":
            return {"passed": True, "issues": []}
        return translations(data)

    Wire(monkeypatch, respond)
    result = await run(
        agent_options=AgentOptions(max_tool_steps=0),
        knowledge_items=[],
        group_audio_ids=["audio"],
        visibility_sequence=1,
    )
    assert result.review_summary["tool_steps"] == 0
    assert result.review_summary["memory_proposals"] == 1
    assert result.review_summary["legacy_analysis_proposals"] == 1
    assert result.knowledge_items[0]["certainty"] == "inferred"
    with pytest.raises(agent.AgentTranslationError) as error:
        await run(agent_options=AgentOptions(max_tool_steps=0, max_memory_items=0))
    assert error.value.code == "AGENT_TRANSLATION_MEMORY_BUDGET_EXHAUSTED"
