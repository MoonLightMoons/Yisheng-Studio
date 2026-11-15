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
                "issues": []
                if reviews > 1
                else [{"id": "b", "category": "meaning", "reason": "称谓错误"}],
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
            return {
                "passed": False,
                "issues": [{"id": "a", "category": "meaning", "reason": "bad"}],
            }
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
                "issues": []
                if reviews > 1
                else [{"id": "a", "category": "meaning", "reason": "fix"}],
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


@pytest.mark.asyncio
@pytest.mark.parametrize("recover", [True, False])
async def test_repair_missing_middle_id_receives_bounded_correction(monkeypatch, recover):
    reviews = 0

    def respond(data):
        nonlocal reviews
        if data["stage"] == "analysis":
            return {"action": "analyze"}
        if data["stage"] == "review":
            reviews += 1
            return {
                "passed": reviews > 1,
                "issues": []
                if reviews > 1
                else [
                    {
                        "id": item["id"],
                        "category": "meaning",
                        "reason": "synthetic issue"
                        if item["id"] != "middle"
                        else "already correct; no change needed",
                    }
                    for item in data["items"]
                ],
            }
        value = translations(data)
        if data["stage"] == "repair":
            if not recover or "protocol_correction" not in data:
                value["translations"] = [
                    entry for entry in value["translations"] if entry["id"] != "middle"
                ]
        return value

    wire = Wire(monkeypatch, respond)
    args = dict(
        items=[{"id": key, "text": "synthetic " + key} for key in ("first", "middle", "last")],
        max_attempts=2,
    )
    if recover:
        result = await run(**args)
        assert set(result.translations) == {"first", "middle", "last"}
        assert result.request_count == 6
    else:
        with pytest.raises(agent.AgentTranslationError) as caught:
            await run(**args)
        assert caught.value.code == "AGENT_TRANSLATION_OUTPUT_INVALID"
    repairs = [data for data in wire.calls if data["stage"] == "repair"]
    assert len(repairs) == 2
    assert "protocol_correction" not in repairs[0]
    assert repairs[1]["protocol_correction"] == {
        "code": "TRANSLATION_IDS_INVALID",
        "missing_ids": ["middle"],
        "missing_count": 1,
        "missing_ids_truncated": False,
        "unknown_id_count": 0,
        "duplicate_id_count": 0,
        "malformed_item_count": 0,
    }
    assert all(
        "protocol_correction" not in data for data in wire.calls if data["stage"] != "repair"
    )
    # A reviewer saying no change is needed is not interpreted by application code.
    assert {item["id"] for item in repairs[0]["items"]} == {"first", "middle", "last"}


@pytest.mark.asyncio
@pytest.mark.parametrize("bad_kind", ["duplicate", "unknown"])
async def test_id_correction_counts_untrusted_ids_without_echo(monkeypatch, bad_kind):
    marker = "untrusted-response-id-" + KEY

    def respond(data):
        if data["stage"] == "analysis":
            return {"action": "analyze"}
        if data["stage"] == "review":
            return {"passed": True, "issues": []}
        value = translations(data)
        if "protocol_correction" not in data:
            value["translations"].append(
                dict(value["translations"][0])
                if bad_kind == "duplicate"
                else {"id": marker, "translation": marker}
            )
        return value

    wire = Wire(monkeypatch, respond)
    result = await run()
    assert result.request_count == 4
    retry = [call for call in wire.calls if call["stage"] == "translate"][1]
    correction = retry["protocol_correction"]
    assert correction["duplicate_id_count"] == (bad_kind == "duplicate")
    assert correction["unknown_id_count"] == (bad_kind == "unknown")
    assert marker not in json.dumps(retry)
    assert correction["missing_ids"] == []


def test_id_correction_is_bounded_to_trusted_requested_ids():
    expected = {str(index).zfill(3) + "x" * 250 for index in range(100)}
    with pytest.raises(agent.AgentTranslationError) as caught:
        agent._validate_translation_ids({"translations": []}, expected)
    feedback = caught.value.correction
    assert feedback["missing_count"] == 100 and feedback["missing_ids_truncated"]
    assert len(feedback["missing_ids"]) == 20
    assert set(feedback["missing_ids"]) <= expected
    assert len(agent._encoded(feedback)) < 8192
    with pytest.raises(agent.AgentTranslationError) as malformed:
        agent._validate_translation_ids(
            {"translations": [None, {"id": []}, {"id": "untrusted"}, {"id": "untrusted"}]},
            {"trusted"},
        )
    assert malformed.value.correction["malformed_item_count"] == 2
    assert malformed.value.correction["duplicate_id_count"] == 1
    assert malformed.value.correction["unknown_id_count"] == 1
    assert "untrusted" not in json.dumps(malformed.value.correction)


@pytest.mark.asyncio
async def test_retry_payload_size_rechecked_before_actual_send(monkeypatch):
    def respond(data):
        payload = {
            "model": "a-new-custom-model-2099",
            "messages": [
                {"role": "system", "content": agent.SYSTEM_MESSAGE},
                {"role": "user", "content": agent._encoded(data).decode()},
            ],
        }
        monkeypatch.setattr(agent, "MAX_REQUEST_BYTES", len(agent._encoded(payload)))
        return {"invalid": "untrusted output " + KEY}

    wire = Wire(monkeypatch, respond)
    with pytest.raises(agent.AgentTranslationError) as caught:
        await run()
    assert caught.value.code == "AGENT_TRANSLATION_REQUEST_TOO_LARGE"
    assert len(wire.calls) == 1


@pytest.mark.asyncio
async def test_http_retries_do_not_create_protocol_correction(monkeypatch):
    attempts = 0

    def respond(data):
        nonlocal attempts
        if data["stage"] == "analysis":
            attempts += 1
            if attempts <= 2:
                return httpx.Response(429 if attempts == 1 else 500, headers={"Retry-After": "0"})
            return {"action": "analyze"}
        if data["stage"] == "review":
            return {"passed": True, "issues": []}
        return translations(data)

    wire = Wire(monkeypatch, respond)
    result = await run(max_attempts=3)
    assert result.request_count == 5
    assert all("protocol_correction" not in call for call in wire.calls)


@pytest.mark.asyncio
async def test_bad_json_retry_feedback_is_static_and_local(monkeypatch):
    def respond(data):
        if data["stage"] == "analysis":
            if "protocol_correction" not in data:
                return httpx.Response(200, text="bad response " + KEY)
            assert data["protocol_correction"] == {"code": "RESPONSE_JSON_INVALID"}
            assert KEY not in json.dumps(data)
            return {"action": "analyze"}
        if data["stage"] == "review":
            return {"passed": True, "issues": []}
        return translations(data)

    wire = Wire(monkeypatch, respond)
    await run()
    assert len(wire.calls) == 4
    assert all("protocol_correction" not in call for call in wire.calls[2:])


def test_review_example_and_stage_guidance_are_consistent():
    examples = agent.SCHEMAS["review"]["examples"]
    assert examples[0] == {"passed": True, "issues": [], "suggestions": []}
    assert agent._review(examples[0], {"synthetic"})["passed"]
    assert not agent._review(examples[1], {"supplied item id"})["passed"]
    assert agent._review(examples[2], {"supplied item id"})["passed"]
    assert "passed=false" in agent.SYSTEM_MESSAGE
    assert "repeat their current translation unchanged" in agent.SYSTEM_MESSAGE


@pytest.mark.asyncio
async def test_valid_tool_after_correction_starts_fresh_request_without_feedback(monkeypatch):
    analysis = 0

    def respond(data):
        nonlocal analysis
        if data["stage"] == "analysis":
            analysis += 1
            if analysis == 1:
                return {"invalid": True}
            if analysis == 2:
                assert "protocol_correction" in data
                return {"action": "search", "query": "Alice", "limit": 1}
            assert "protocol_correction" not in data
            return {"action": "analyze"}
        if data["stage"] == "review":
            return {"passed": True, "issues": []}
        return translations(data)

    wire = Wire(monkeypatch, respond)
    result = await run()
    assert result.request_count == 5 and result.review_summary["tool_steps"] == 1
    assert [call["stage"] for call in wire.calls] == ["analysis"] * 3 + ["translate", "review"]


@pytest.mark.asyncio
async def test_http_and_format_failures_share_attempt_budget(monkeypatch):
    attempts = 0

    def respond(data):
        nonlocal attempts
        if data["stage"] == "analysis":
            attempts += 1
            if attempts == 1:
                return httpx.Response(500, headers={"Retry-After": "0"})
            if attempts == 2:
                assert "protocol_correction" not in data
                return {"wrong": True}
            assert data["protocol_correction"] == {"code": "STAGE_OUTPUT_INVALID"}
            return {"action": "analyze"}
        if data["stage"] == "review":
            return {"passed": True, "issues": []}
        return translations(data)

    wire = Wire(monkeypatch, respond)
    result = await run(max_attempts=3, agent_options=AgentOptions(max_requests=5))
    assert result.request_count == len(wire.calls) == 5


@pytest.mark.asyncio
async def test_format_correction_cannot_exceed_single_attempt(monkeypatch):
    wire = Wire(monkeypatch, lambda data: {"wrong": True})
    with pytest.raises(agent.AgentTranslationError) as caught:
        await run(max_attempts=1)
    assert caught.value.code == "AGENT_TRANSLATION_OUTPUT_INVALID"
    assert len(wire.calls) == 1


@pytest.mark.asyncio
@pytest.mark.parametrize("content", [False, True])
async def test_retry_logs_exact_actual_payload_and_secret_safe_feedback(
    monkeypatch, tmp_path, content
):
    from app.application.execution_logging import bind_run

    from test_adapter_execution_logging import records, writer_at

    marker = "unknown-id-" + KEY

    def respond(data):
        if data["stage"] == "analysis":
            return {"action": "analyze"}
        if data["stage"] == "review":
            return {"passed": True, "issues": []}
        value = translations(data)
        if "protocol_correction" not in data:
            value["translations"].append({"id": marker, "translation": marker})
        return value

    wire = Wire(monkeypatch, respond)
    sent = []
    original_handle = wire.handle

    async def handle(request):
        sent.append(json.loads(request.content))
        return await original_handle(request)

    wire.handle = handle
    writer = writer_at(tmp_path / "retry-logs", content)
    with bind_run(writer):
        await run()
    events = records(writer)
    assert KEY not in json.dumps(events)
    starts = [event for event in events if event["event"] == "request.started"]
    assert len(starts) == len(sent) == 4
    if content:
        assert [event["body"] for event in starts] == [writer.clean(payload) for payload in sent]
        retry = json.loads(starts[2]["body"]["messages"][1]["content"])
        assert retry["protocol_correction"]["unknown_id_count"] == 1
    else:
        assert all("body" not in event for event in events)
    assert marker not in json.dumps(sent)


@pytest.mark.asyncio
async def test_cancellation_during_feedback_retry_still_joins_io(monkeypatch):
    def respond(data):
        wire.block = True
        return {"wrong": True}

    wire = Wire(monkeypatch, respond)
    cancel = asyncio.Event()
    task = asyncio.create_task(run(cancel_event=cancel))

    async def retry_reached():
        while len(wire.calls) < 2:
            await asyncio.sleep(0)

    await asyncio.wait_for(retry_reached(), 2)
    cancel.set()
    with pytest.raises(agent.AgentTranslationCancelled):
        await task
    assert len(wire.calls) == 2
    assert "protocol_correction" in wire.calls[1]
    assert wire.closed and all(client.is_closed for client in wire.clients)


@pytest.mark.asyncio
@pytest.mark.parametrize("in_issues", [True, False])
async def test_equivalent_phrasing_style_is_nonblocking_without_extra_rounds(
    monkeypatch, in_issues
):
    note = {
        "id": "a",
        "category": "style",
        "reason": "Optional natural synonym or sentence rhythm; meaning is preserved",
    }

    def respond(data):
        if data["stage"] == "analysis":
            return {"action": "analyze"}
        if data["stage"] == "review":
            return {
                "passed": not in_issues,
                "issues": [note] if in_issues else [],
                "suggestions": [] if in_issues else [note],
            }
        return {
            "language": "en",
            "translations": [{"id": "a", "translation": "The flowers look lovely."}],
        }

    wire = Wire(monkeypatch, respond)
    result = await run(items=[{"id": "a", "text": "The flowers are beautiful."}])
    assert result.request_count == 3
    assert [call["stage"] for call in wire.calls] == ["analysis", "translate", "review"]
    assert result.review_summary["passed"] and result.review_summary["repairs"] == 0
    assert result.review_summary["issues_found"] == 0
    assert result.review_summary["suggestions"] == [note]
    assert result.review_summary["suggestion_count"] == 1
    assert not result.review_summary["suggestions_truncated"]


@pytest.mark.asyncio
@pytest.mark.parametrize("persists", [False, True])
async def test_meaning_error_requires_repair_and_cannot_soft_pass(monkeypatch, persists):
    reviews = 0

    def respond(data):
        nonlocal reviews
        if data["stage"] == "analysis":
            return {"action": "analyze"}
        if data["stage"] == "review":
            reviews += 1
            blocked = persists or reviews == 1
            return {
                "passed": not blocked,
                "issues": [
                    {
                        "id": "a",
                        "category": "meaning",
                        "reason": "Source says open; translation says shut",
                    }
                ]
                if blocked
                else [],
            }
        return {
            "language": "en",
            "translations": [
                {
                    "id": "a",
                    "translation": "The door is open."
                    if data["stage"] == "repair"
                    else "The door is shut.",
                }
            ],
        }

    wire = Wire(monkeypatch, respond)
    if persists:
        with pytest.raises(agent.AgentTranslationError) as caught:
            await run(
                items=[{"id": "a", "text": "The door is open."}],
                agent_options=AgentOptions(max_review_rounds=1),
            )
        assert caught.value.code == "AGENT_TRANSLATION_QUALITY_LIMIT"
        assert reviews == 2
    else:
        result = await run(items=[{"id": "a", "text": "The door is open."}])
        assert result.translations["a"] == "The door is open."
        assert result.review_summary["repairs"] == 1
        assert result.review_summary["issues_found"] == 1
        assert result.review_summary["suggestions"] == []
    assert any(call["stage"] == "repair" for call in wire.calls)


@pytest.mark.parametrize(
    "value",
    [
        {"passed": True, "issues": [{"id": "a", "reason": "missing category"}]},
        {"passed": False, "issues": [{"id": "a", "reason": "unknown", "category": "minor"}]},
        {
            "passed": False,
            "issues": [{"id": "forged", "reason": "unknown item", "category": "style"}],
        },
        {"passed": True, "issues": [{"id": "a", "reason": "real error", "category": "meaning"}]},
        {
            "passed": True,
            "issues": [],
            "suggestions": [{"id": "a", "reason": "real error", "category": "omission"}],
        },
        {"passed": True, "issues": [], "suggestions": [{"id": "a", "reason": "missing category"}]},
        {
            "passed": True,
            "issues": [],
            "suggestions": [{"id": "forged", "reason": "fake", "category": "style"}],
        },
        {"passed": False, "issues": [], "suggestions": []},
        {"passed": True, "issues": [], "suggestions": "not a list"},
        {
            "passed": False,
            "issues": [{"id": "a", "reason": "bad", "category": "style", "extra": 1}],
        },
    ],
)
def test_invalid_or_unsafe_review_classification_is_never_laundered(value):
    with pytest.raises(agent.AgentTranslationError) as caught:
        agent._review(value, {"a"})
    assert caught.value.code == "AGENT_TRANSLATION_OUTPUT_INVALID"
    assert caught.value.correction["code"] == "REVIEW_SCHEMA_INVALID"
    assert "forged" not in json.dumps(caught.value.correction)


@pytest.mark.parametrize(
    "category",
    ["meaning", "omission", "addition", "terminology", "target_language", "explicit_requirement"],
)
def test_each_substantive_category_blocks_without_reason_keyword_guessing(category):
    review = agent._review(
        {
            "passed": False,
            "issues": [
                {"id": "a", "reason": "already correct; no change needed", "category": category}
            ],
        },
        {"a"},
    )
    assert not review["passed"] and len(review["issues"]) == 1


@pytest.mark.asyncio
async def test_missing_issue_category_retries_with_static_schema_feedback(monkeypatch):
    def respond(data):
        if data["stage"] == "analysis":
            return {"action": "analyze"}
        if data["stage"] == "review":
            if "protocol_correction" not in data:
                return {
                    "passed": False,
                    "issues": [{"id": "a", "reason": "untrusted reason " + KEY}],
                }
            feedback = data["protocol_correction"]
            assert feedback["code"] == "REVIEW_SCHEMA_INVALID"
            assert feedback["required_issue_fields"] == ["id", "reason", "category"]
            assert "style" in feedback["issue_categories"]
            assert KEY not in json.dumps(data)
            return {"passed": True, "issues": []}
        return translations(data)

    wire = Wire(monkeypatch, respond)
    result = await run()
    assert result.request_count == len(wire.calls) == 4
    assert result.review_summary["repairs"] == 0


@pytest.mark.asyncio
async def test_only_final_passing_batch_suggestions_are_retained(monkeypatch):
    reviews = 0

    def respond(data):
        nonlocal reviews
        if data["stage"] == "analysis":
            return {"action": "analyze"}
        if data["stage"] == "review":
            reviews += 1
            return {
                "passed": reviews > 1,
                "issues": []
                if reviews > 1
                else [{"id": "a", "reason": "wrong event", "category": "meaning"}],
                "suggestions": [
                    {
                        "id": "b",
                        "reason": "final note" if reviews > 1 else "stale note",
                        "category": "style",
                    }
                ],
            }
        return translations(data)

    Wire(monkeypatch, respond)
    result = await run(items=[{"id": "a", "text": "one"}, {"id": "b", "text": "two"}])
    assert result.review_summary["issues_found"] == 1
    assert result.review_summary["suggestions"] == [
        {"id": "b", "reason": "final note", "category": "style"}
    ]
    assert result.review_summary["suggestion_count"] == 1


@pytest.mark.asyncio
async def test_review_history_contains_actual_repairs_and_stays_in_batch(monkeypatch):
    reviews, repairs = {}, {}

    def respond(data):
        item_id = data["items"][0]["id"]
        if data["stage"] == "analysis":
            assert "review_history" not in data
            return {"action": "analyze"}
        if data["stage"] == "review":
            count = reviews.get(item_id, 0) + 1
            reviews[item_id] = count
            history = data["review_history"]
            assert len(history) == min(2, count - 1)
            assert [entry["round"] for entry in history] == list(range(max(1, count - 2), count))
            for entry in history:
                assert entry["issues"] == [
                    {"id": item_id, "reason": "source-grounded defect", "category": "meaning"}
                ]
                assert entry["repairs"] == [
                    {"id": item_id, "translation": "actual revision " + str(entry["round"])}
                ]
                assert not entry["truncated"] and entry["omitted_count"] == 0
            return {
                "passed": count == 4,
                "issues": []
                if count == 4
                else [{"id": item_id, "reason": "source-grounded defect", "category": "meaning"}],
            }
        if data["stage"] == "repair":
            assert "review_history" not in data
            repairs[item_id] = repairs.get(item_id, 0) + 1
            return {
                "language": "zh",
                "translations": [
                    {"id": item_id, "translation": "actual revision " + str(repairs[item_id])}
                ],
            }
        assert "review_history" not in data
        return translations(data)

    wire = Wire(monkeypatch, respond)
    result = await run(
        items=[{"id": "a", "text": "batch one"}, {"id": "b", "text": "batch two"}],
        batch_size=1,
        context_segments=0,
        agent_options=AgentOptions(max_review_rounds=3),
    )
    assert result.review_summary["repairs"] == 6
    assert result.request_count == len(wire.calls) == 18
    assert reviews == {"a": 4, "b": 4}


def test_review_history_retains_complete_pairs_with_explicit_size_omissions():
    issues = [
        {"id": key, "reason": "meaning error", "category": "meaning"}
        for key in ("small", "large", "next")
    ]
    fixed = {"small": "actual small fix", "large": "界" * 10000, "next": "another actual fix"}
    history = agent._review_history_entry(1, issues, fixed)
    assert len(agent._encoded(history)) <= 16384
    assert history["truncated"] and history["omitted_count"] == 1
    assert [entry["id"] for entry in history["repairs"]] == ["small", "next"]
    assert all(entry["translation"] == fixed[entry["id"]] for entry in history["repairs"])


@pytest.mark.asyncio
async def test_suggestions_are_bounded_but_count_covers_all_final_batches(monkeypatch):
    def respond(data):
        if data["stage"] == "analysis":
            return {"action": "analyze"}
        if data["stage"] == "review":
            return {
                "passed": True,
                "issues": [],
                "suggestions": [
                    {"id": item["id"], "reason": "optional style", "category": "style"}
                    for item in data["items"]
                ],
            }
        return translations(data)

    Wire(monkeypatch, respond)
    result = await run(
        items=[{"id": "item" + str(index), "text": "synthetic"} for index in range(101)],
        batch_size=100,
        max_batch_characters=6000,
        context_segments=0,
    )
    summary = result.review_summary
    assert summary["passed"] and len(summary["suggestions"]) == 100
    assert summary["suggestion_count"] == 101 and summary["suggestions_truncated"]
    assert summary["issues_found"] == 0 and summary["repairs"] == 0


def reference_repair_wire(monkeypatch, mutate=None):
    reviews = 0
    repairs = 0

    def respond(data):
        nonlocal reviews, repairs
        if data["stage"] == "analysis":
            return {"action": "analyze"}
        if data["stage"] == "review":
            reviews += 1
            return {
                "passed": reviews > 1,
                "issues": []
                if reviews > 1
                else [{"id": "b", "category": "meaning", "reason": "synthetic substantive error"}],
            }
        if data["stage"] == "repair":
            repairs += 1
            result = {
                "language": "zh",
                "translations": [
                    {"id": "b", "translation": "corrected b"},
                    *data["reference_translations"],
                ],
            }
            if mutate:
                mutate(result, data, repairs)
            return result
        return translations(data)

    return Wire(monkeypatch, respond)


@pytest.mark.asyncio
async def test_repair_accepts_exact_reference_echo_on_first_attempt_and_applies_targets_only(
    monkeypatch,
):
    wire = reference_repair_wire(monkeypatch)
    items = [{"id": key, "text": "source " + key} for key in ("a", "b", "c")]
    result = await run(items=items)
    assert result.request_count == len(wire.calls) == 5
    assert result.translations == {"a": "译source a", "b": "corrected b", "c": "译source c"}
    repair = next(call for call in wire.calls if call["stage"] == "repair")
    assert repair["items"] == [items[1]]
    assert repair["requested_ids"] == ["b"]
    assert repair["current_translations"] == [{"id": "b", "translation": "译source b"}]
    assert repair["reference_translations"] == [
        {"id": "a", "translation": "译source a"},
        {"id": "c", "translation": "译source c"},
    ]
    last_review = [call for call in wire.calls if call["stage"] == "review"][-1]
    assert last_review["review_history"][0]["repairs"] == [
        {"id": "b", "translation": "corrected b"}
    ]


@pytest.mark.asyncio
@pytest.mark.parametrize("recover", [True, False])
async def test_repair_reference_changes_are_rejected_with_trusted_bounded_feedback(
    monkeypatch, recover
):
    def mutate(value, data, attempt):
        if attempt == 1 or not recover:
            value["translations"][1] = {"id": "a", "translation": "tampered reference " + KEY}

    wire = reference_repair_wire(monkeypatch, mutate)
    args = {"items": [{"id": key, "text": "source " + key} for key in ("a", "b", "c")]}
    if recover:
        result = await run(**args)
        assert result.translations["a"] == "译source a"
    else:
        with pytest.raises(agent.AgentTranslationError) as caught:
            await run(**args)
        assert caught.value.code == "AGENT_TRANSLATION_OUTPUT_INVALID"
    repairs = [call for call in wire.calls if call["stage"] == "repair"]
    assert len(repairs) == 2
    correction = repairs[1]["protocol_correction"]
    assert correction == {
        "code": "READ_ONLY_REFERENCE_CHANGED",
        "reference_ids": ["a"],
        "reference_count": 1,
        "reference_ids_truncated": False,
    }
    assert KEY not in json.dumps(correction)


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "invalid",
    [
        "missing_target",
        "unknown",
        "duplicate_reference",
        "duplicate_target",
        "blank_target",
        "blank_reference",
        "malformed_reference",
        "extra_field",
        "language",
    ],
)
async def test_repair_reference_tolerance_never_accepts_invalid_output(monkeypatch, invalid):
    def mutate(value, data, attempt):
        entries = value["translations"]
        if invalid == "missing_target":
            entries.pop(0)
        elif invalid == "unknown":
            entries.append({"id": "unknown-" + KEY, "translation": "not trusted"})
        elif invalid == "duplicate_reference":
            entries.append(dict(entries[1]))
        elif invalid == "duplicate_target":
            entries.append(dict(entries[0]))
        elif invalid == "blank_target":
            entries[0]["translation"] = " "
        elif invalid == "blank_reference":
            entries[1] = {"id": entries[1]["id"], "translation": " "}
        elif invalid == "malformed_reference":
            entries[1] = {"id": entries[1]["id"]}
        elif invalid == "extra_field":
            entries[1] = {**entries[1], "extra": "untrusted"}
        else:
            value["language"] = "en"

    wire = reference_repair_wire(monkeypatch, mutate)
    with pytest.raises(agent.AgentTranslationError) as caught:
        await run(items=[{"id": key, "text": "source " + key} for key in ("a", "b", "c")])
    assert caught.value.code == "AGENT_TRANSLATION_OUTPUT_INVALID"
    repairs = [call for call in wire.calls if call["stage"] == "repair"]
    assert len(repairs) == 2
    assert KEY not in json.dumps(repairs[1]["protocol_correction"])


@pytest.mark.asyncio
async def test_repair_references_are_latest_round_and_never_cross_batches(monkeypatch):
    reviews, actual = {}, {}

    def respond(data):
        batch = data["items"][0]["id"][0]
        if data["stage"] == "analysis":
            return {"action": "analyze"}
        if data["stage"] == "translate":
            value = translations(data)
            actual[batch] = {entry["id"]: entry["translation"] for entry in value["translations"]}
            return value
        if data["stage"] == "review":
            reviews[batch] = reviews.get(batch, 0) + 1
            count = reviews[batch]
            return {
                "passed": count == 3,
                "issues": []
                if count == 3
                else [
                    {"id": batch + str(count), "category": "meaning", "reason": "synthetic error"}
                ],
            }
        target = data["requested_ids"][0]
        assert data["current_translations"] == [
            {"id": target, "translation": actual[batch][target]}
        ]
        references = {entry["id"]: entry["translation"] for entry in data["reference_translations"]}
        assert references == {key: text for key, text in actual[batch].items() if key != target}
        assert all(key.startswith(batch) for key in references)
        if target.endswith("2"):
            assert references[batch + "1"] == "actual correction " + batch + "1"
        actual[batch][target] = "actual correction " + target
        return {
            "language": "zh",
            "translations": [
                {"id": target, "translation": actual[batch][target]},
                *data["reference_translations"],
            ],
        }

    wire = Wire(monkeypatch, respond)
    result = await run(
        items=[
            {"id": batch + str(index), "text": "synthetic"}
            for batch in ("a", "b")
            for index in (1, 2)
        ],
        batch_size=2,
        context_segments=0,
    )
    assert result.request_count == len(wire.calls) == 14
    assert result.review_summary["repairs"] == 4


def test_repair_reference_change_feedback_is_bounded_without_echoing_text():
    references = {"ref" + str(index): "trusted reference" for index in range(100)}
    value = {
        "translations": [
            {"id": "target", "translation": "fixed"},
            *[{"id": key, "translation": "untrusted " + KEY} for key in references],
        ]
    }
    with pytest.raises(agent.AgentTranslationError) as caught:
        agent._validate_repair_ids(value, {"target"}, references)
    correction = caught.value.correction
    assert correction["reference_count"] == 100 and correction["reference_ids_truncated"]
    assert len(correction["reference_ids"]) == 20
    assert set(correction["reference_ids"]) <= references.keys()
    assert KEY not in json.dumps(correction)


@pytest.mark.asyncio
async def test_repair_split_payload_is_logged_exactly_and_only_target_fix_is_applied(
    monkeypatch, tmp_path
):
    from app.application.execution_logging import bind_run

    from test_adapter_execution_logging import records, writer_at

    wire = reference_repair_wire(monkeypatch)
    sent = []
    original = wire.handle

    async def handle(request):
        sent.append(json.loads(request.content))
        return await original(request)

    wire.handle = handle
    writer = writer_at(tmp_path / "repair-payload-logs", True)
    with bind_run(writer):
        await run(
            items=[{"id": key, "text": "synthetic " + key} for key in ("a", "b", "c")],
            max_attempts=1,
        )
    events = records(writer)
    starts = [event for event in events if event["event"] == "request.started"]
    assert len(starts) == len(sent) == 5
    assert [event["body"] for event in starts] == [writer.clean(payload) for payload in sent]
    repair = next(event for event in starts if event["stage"] == "repair")
    payload = json.loads(repair["body"]["messages"][1]["content"])
    assert payload["requested_ids"] == ["b"]
    assert [entry["id"] for entry in payload["current_translations"]] == ["b"]
    assert [entry["id"] for entry in payload["reference_translations"]] == ["a", "c"]
    repaired = [event for event in events if event["event"] == "repair.completed"]
    assert len(repaired) == 1 and repaired[0]["body"]["repairs"] == {"b": "corrected b"}
