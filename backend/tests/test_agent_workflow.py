import asyncio
import json
from copy import deepcopy
from dataclasses import replace

import pytest
from app.adapters.agent_translation import AgentTranslationResult
from app.domain.agent_translation import AgentMemory, AgentOptions, new_memory
from app.domain.node_execution import NodeExecutionError
from app.domain.node_registry import NODE_DEFINITIONS
from app.main import create_app
from app.providers.mock.providers import MockASRProvider
from httpx import ASGITransport, AsyncClient

from test_audio_groups import create_group, update
from test_batches import finished
from test_batches import setup as batch_setup
from test_llm_translate_node import setup
from test_source_scopes import canvas, grouped, run_target
from test_workflow import tiny_wav


async def save(client, pid, document, nodes, edges):
    response = await client.put(
        f"/api/v1/projects/{pid}/workflow",
        json={"expected_revision": document["revision"], "nodes": nodes, "edges": edges},
    )
    assert response.status_code == 200, response.text
    return response.json()


async def batch(client, app, pid, document, request_id):
    response = await client.post(
        f"/api/v1/projects/{pid}/batches",
        json={
            "workflow_revision": document["workflow_revision"],
            "target": {"kind": "source", "node_id": "input"},
            "request_id": request_id,
        },
    )
    assert response.status_code == 202, response.text
    result = await finished(app, pid, response.json()["id"])
    assert result.status == "completed", result.model_dump()
    return result


@pytest.mark.asyncio
@pytest.mark.parametrize("mode", ["continuous", "shared"])
async def test_two_phase_explicit_text_agent_memory_and_zero_asr_rerun(tmp_path, monkeypatch, mode):
    app = create_app(tmp_path)
    app.state.jobs.delay_ms = 0
    calls = []
    fail_audio = set()

    async def translate(**kwargs):
        calls.append(kwargs)
        if kwargs["source_id"] in fail_audio:
            fail_audio.remove(kwargs["source_id"])
            raise NodeExecutionError("AGENT_TRANSLATION_REVIEW_FAILED", "review failed")
        item = kwargs["items"][0]
        prior = (kwargs["memory"] or {}).get("items", [])
        memory = [
            *prior,
            {
                "kind": "term",
                "key": kwargs["source_id"],
                "value": "fixed",
                "evidence": [
                    {
                        "source_id": kwargs["source_id"],
                        "segment_id": item["id"],
                        "quote": item["text"][:10],
                    }
                ],
            },
        ]
        return AgentTranslationResult(
            {i["id"]: "translated " + i["text"] for i in kwargs["items"]},
            "en",
            3,
            {},
            memory,
            {"review_rounds": 1, "issues_found": 0},
        )

    monkeypatch.setattr("app.adapters.agent_translation.translate", translate)
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        pid, aid, original = await setup(client)
        response = await client.post(
            f"/api/v1/projects/{pid}/audios",
            files={"file": ("second.wav", tiny_wav(), "audio/wav")},
            data={"source_language": "ja"},
        )
        aids = [aid, response.json()["audio"]["id"]]
        group = await create_group(client, pid, audio_ids=aids, mode=mode)
        nodes = [deepcopy(n) for n in original["nodes"] if n["id"] in {"input", "asr", "raw"}]
        nodes[0]["config"] = {"group_id": group["id"]}
        ids = {n["id"] for n in nodes}
        edges = [e for e in original["edges"] if e["source"] in ids and e["target"] in ids]
        first = await save(client, pid, original, nodes, edges)
        asr_batch = await batch(client, app, pid, first, "asr-stage")
        candidates = (
            await client.get(f"/api/v1/projects/{pid}/audio-groups/{group['id']}/result-candidates")
        ).json()
        assert candidates["audio_ids"] == aids
        assert all(m["candidates"][0]["node_type"] == "asr" for m in candidates["members"])
        selections = [
            {
                "audio_id": m["audio_id"],
                **{k: m["candidates"][0][k] for k in ("run_id", "node_id", "port", "text_sha256")},
            }
            for m in candidates["members"]
        ]
        assert [s["run_id"] for s in selections] == [i.run_id for i in asr_batch.items]

        async def forbidden(*args, **kwargs):
            raise AssertionError("second phase must not recognize audio")

        monkeypatch.setattr(MockASRProvider, "transcribe", forbidden)
        nodes = deepcopy(original["nodes"])
        for node in nodes:
            if node["id"] == "input":
                node["config"] = {"group_id": group["id"]}
            if node["id"] == "asr":
                node["type"] = "group_transcript"
            if node["id"] == "llm1":
                node["type"] = "agent_translate"
        nodes.append(
            {
                "id": "corpus",
                "type": "group_text",
                "config": {"group_id": group["id"], "selections": selections},
            }
        )
        edges = deepcopy(original["edges"])
        for target in ("asr", "llm1"):
            edges.append(
                {
                    "id": "corpus-" + target,
                    "source": "corpus",
                    "source_port": "group_corpus",
                    "target": target,
                    "target_port": "group_corpus",
                }
            )
        bad = deepcopy(nodes)
        next(n for n in bad if n["id"] == "corpus")["config"]["selections"][0]["node_id"] = (
            "missing"
        )
        rejected = await client.put(
            f"/api/v1/projects/{pid}/workflow",
            json={"expected_revision": first["revision"], "nodes": bad, "edges": edges},
        )
        assert (
            rejected.status_code == 422
            and rejected.json()["error"]["code"] == "GROUP_TEXT_RESULT_INVALID"
        )
        second = await save(client, pid, first, nodes, edges)
        assert second["resource_snapshots"]["corpus"]["members"][0]["transcript"]["segments"]
        translated = await batch(client, app, pid, second, "agent-stage")
        assert len(calls) == 2 and calls[0]["memory"] is None
        if mode == "continuous":
            assert len(calls[1]["memory"]["items"]) == 1
        else:
            assert calls[1]["memory"] is None
        run = app.state.store.load_workflow_run(pid, aids[1], translated.items[1].run_id)
        if mode == "continuous":
            assert run.memory_predecessors["llm1"]["source_sequence"] == 1
        else:
            assert run.memory_predecessors == {}
        assert next(r for r in run.nodes if r.node_id == "llm1").agent_report[
            "memory_item_count"
        ] == (2 if mode == "continuous" else 1)
        legacy_report = next(r for r in run.nodes if r.node_id == "llm1").agent_report
        assert not {"suggestions", "suggestion_count", "suggestions_truncated"}.intersection(
            legacy_report
        )
        # Output-only rerun must restore both transcript and memory, with no cloud calls.
        response = await client.post(
            f"/api/v1/projects/{pid}/audios/{aids[1]}/workflow-runs",
            json={
                "request_id": "output-rerun",
                "workflow_revision": second["workflow_revision"],
                "source_node_id": "input",
                "rerun": {"source_run_id": run.id, "from_node_id": "output"},
            },
        )
        assert response.status_code == 202, response.text
        await asyncio.gather(*app.state.jobs.tasks.values())
        assert len(calls) == 2
        reused = app.state.store.load_workflow_run(pid, aids[1], response.json()["id"])
        assert reused.status.value == "completed"
        assert next(r for r in reused.nodes if r.node_id == "llm1").execution_kind == "reused"
        # An explicit retry carries the original successful predecessor, never a latest run.
        fail_audio.add(aids[1])
        failed_response = await client.post(
            f"/api/v1/projects/{pid}/batches",
            json={
                "workflow_revision": second["workflow_revision"],
                "target": {"kind": "source", "node_id": "input"},
                "request_id": "agent-partial",
            },
        )
        failed = await finished(app, pid, failed_response.json()["id"])
        assert failed.status == "partial"
        retry_response = await client.post(
            f"/api/v1/projects/{pid}/batches/{failed.id}/retry",
            json={"request_id": "agent-retry", "include_partial": True},
        )
        assert retry_response.status_code == 202, retry_response.text
        retried = await finished(app, pid, retry_response.json()["id"])
        assert retried.status == "completed", retried.model_dump()
        retried_run = app.state.store.load_workflow_run(pid, aids[1], retried.items[0].run_id)
        if mode == "continuous":
            assert retried_run.memory_predecessors["llm1"]["run_id"] == failed.items[0].run_id
        else:
            assert retried_run.memory_predecessors == {}
        # Same node ID and audio cannot inject old group memory into a new group.
        other = await create_group(client, pid, audio_ids=aids, mode="continuous")
        changed = deepcopy(nodes)
        for node in changed:
            if node["id"] in {"input", "corpus"}:
                node["config"]["group_id"] = other["id"]
        third = await save(client, pid, second, changed, edges)
        response = await client.post(
            f"/api/v1/projects/{pid}/audios/{aids[1]}/workflow-runs/plan",
            json={
                "workflow_revision": third["workflow_revision"],
                "source_node_id": "input",
                "rerun": {"source_run_id": run.id, "from_node_id": "llm1"},
            },
        )
        assert response.json()["issues"][0]["code"] == (
            "AGENT_MEMORY_SCOPE_MISMATCH" if mode == "continuous" else "RERUN_UPSTREAM_CHANGED"
        )
        # A stale saved group revision must fail, never use newly changed background.
        await client.put(
            f"/api/v1/projects/{pid}/audio-groups/{other['id']}",
            json=update(other, background="changed"),
        )
        response = await client.post(
            f"/api/v1/projects/{pid}/batches",
            json={
                "workflow_revision": third["workflow_revision"],
                "target": {"kind": "source", "node_id": "input"},
                "request_id": "stale",
            },
        )
        assert (
            response.status_code == 422
            and response.json()["error"]["code"] == "GROUP_REVISION_CONFLICT"
        )


def test_agent_options_memory_digest_and_generic_contract():
    assert NODE_DEFINITIONS["agent_translate"].memory_output_port == "agent_memory"
    assert AgentOptions().max_requests == 64
    with pytest.raises(ValueError):
        AgentOptions(max_requests=201)
    memory = new_memory([])
    AgentMemory.model_validate(memory)
    with pytest.raises(ValueError):
        AgentMemory.model_validate({**memory, "parent_digest": "0" * 64})


@pytest.mark.asyncio
async def test_unrelated_source_memory_does_not_block_non_agent_continuous_retry(
    tmp_path, monkeypatch
):
    app = create_app(tmp_path)
    app.state.jobs.delay_ms = 0
    original = NODE_DEFINITIONS["audio_output"]
    failed = False

    async def execute(context):
        nonlocal failed
        if (
            context.run.source_node_id == "s0"
            and context.run.batch_source_sequence == 2
            and not failed
        ):
            failed = True
            raise NodeExecutionError("TEST_FAILED", "failed once")
        return await original.execute(context)

    async def remembered(context):
        result = await original.execute(context)
        result.add("agent_memory", new_memory([]))
        return result

    monkeypatch.setitem(NODE_DEFINITIONS, "audio_output", replace(original, execute=execute))
    monkeypatch.setitem(
        NODE_DEFINITIONS,
        "remembered_output",
        replace(
            original,
            type="remembered_output",
            output_ports=("agent_memory",),
            execute=remembered,
            memory_output_port="agent_memory",
        ),
    )
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        pid, aids, document = await batch_setup(client, 3)
        groups = [
            await grouped(client, pid, aids[:2], "continuous"),
            await grouped(client, pid, aids[2:]),
        ]
        document = await canvas(client, pid, document, groups)
        for node in document["nodes"]:
            if node["id"] == "o1":
                node["type"] = "remembered_output"
        document = await save(client, pid, document, document["nodes"], document["edges"])
        response = await run_target(client, pid, document, {"kind": "canvas"})
        initial = await finished(app, pid, response.json()["id"])
        assert [i.status for i in initial.items] == ["completed", "failed", "completed"]
        response = await client.post(
            f"/api/v1/projects/{pid}/batches/{initial.id}/retry", json={"request_id": "retry"}
        )
        assert response.status_code == 202, response.text
        retried = await finished(app, pid, response.json()["id"])
        assert retried.status == "completed" and len(retried.items) == 1
        run = app.state.store.load_workflow_run(pid, aids[1], retried.items[0].run_id)
        assert run.memory_predecessors == {}


@pytest.mark.parametrize("previous_version", ["2", "3", "4"])
def test_agent_execution_version_invalidates_only_its_own_fingerprint(
    monkeypatch, previous_version
):
    from app.application.workflow_reuse import node_fingerprint
    from app.domain.workflow import WorkflowNode

    definition = NODE_DEFINITIONS["agent_translate"]
    assert definition.execution_version == "5"
    agent_node = WorkflowNode(id="agent", type="agent_translate", config={"context": "Translate"})
    asr_node = WorkflowNode(id="recognition", type="asr", config={})
    current_agent = node_fingerprint(agent_node, {}, [], {}, {})
    current_asr = node_fingerprint(asr_node, {}, [], {}, {})
    monkeypatch.setitem(
        NODE_DEFINITIONS, "agent_translate", replace(definition, execution_version=previous_version)
    )
    assert node_fingerprint(agent_node, {}, [], {}, {}) != current_agent
    assert node_fingerprint(asr_node, {}, [], {}, {}) == current_asr


@pytest.mark.asyncio
@pytest.mark.parametrize("previous_version", ["2", "3", "4"])
async def test_prior_agent_checkpoint_rejected_but_asr_reused_without_history_changes(
    tmp_path, monkeypatch, previous_version
):
    from test_workflow_reuse import plan, rerun_body, submit

    app = create_app(tmp_path)
    app.state.jobs.delay_ms = 0
    agent_calls = []

    async def translate(**kwargs):
        agent_calls.append(kwargs)
        return AgentTranslationResult(
            {item["id"]: "translated" for item in kwargs["items"]},
            "en",
            3,
            {},
            [],
            {"passed": True},
        )

    monkeypatch.setattr("app.adapters.agent_translation.translate", translate)
    definition = NODE_DEFINITIONS["agent_translate"]
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        pid, aid, document = await setup(client)
        nodes = deepcopy(document["nodes"])
        next(node for node in nodes if node["id"] == "llm1")["type"] = "agent_translate"
        document = await save(client, pid, document, nodes, document["edges"])
        monkeypatch.setitem(
            NODE_DEFINITIONS,
            "agent_translate",
            replace(definition, execution_version=previous_version),
        )
        old = await submit(
            client,
            app,
            pid,
            aid,
            {"workflow_revision": document["workflow_revision"], "request_id": "old-agent"},
        )
        assert old.status.value == "completed"
        old_path = app.state.store.workflow_run_dir(pid, aid, old.id)
        old_files = {
            str(path.relative_to(old_path)): path.read_bytes()
            for path in old_path.rglob("*")
            if path.is_file()
        }
        monkeypatch.setitem(NODE_DEFINITIONS, "agent_translate", definition)
        output_plan = await plan(client, pid, aid, rerun_body(document, old, node="output"))
        assert not output_plan["valid"]
        assert any(
            issue["code"] == "RERUN_UPSTREAM_CHANGED" and issue["node_id"] == "llm1"
            for issue in output_plan["issues"]
        )
        restart = rerun_body(document, old, node="llm1", request="new-agent")
        restart_plan = await plan(client, pid, aid, restart)
        assert restart_plan["valid"] and "asr" in restart_plan["reuse_node_ids"]

        async def forbidden(*args, **kwargs):
            raise AssertionError("ASR checkpoint must be reused")

        monkeypatch.setattr(MockASRProvider, "transcribe", forbidden)
        current = await submit(client, app, pid, aid, restart)
        assert current.status.value == "completed"
        assert (
            next(node for node in current.nodes if node.node_id == "asr").execution_kind == "reused"
        )
        assert len(agent_calls) == 2
        assert old_files == {
            str(path.relative_to(old_path)): path.read_bytes()
            for path in old_path.rglob("*")
            if path.is_file()
        }


@pytest.mark.asyncio
@pytest.mark.parametrize("result_kind", ["suggestions", "explicit_failure", "quality_limit"])
async def test_agent_advice_requires_passed_review_before_subtitles_and_publication(
    tmp_path, monkeypatch, result_kind
):
    from app.domain.knowledge import propose_items
    from app.storage.knowledge_store import KnowledgeStore

    from test_llm_translate_node import start

    app = create_app(tmp_path)
    app.state.jobs.delay_ms = 0
    expected_advice = []

    async def transcribe(self, audio, project):
        from app.domain.transcript import Segment, Transcript

        return Transcript(
            project_id=project.id,
            stage="raw",
            language="ja",
            segments=[Segment(id="synthetic-id", start=0, end=1, source_text="合成原文")],
        )

    monkeypatch.setattr(MockASRProvider, "transcribe", transcribe)

    async def translate(**kwargs):
        if result_kind == "quality_limit":
            raise NodeExecutionError("AGENT_TRANSLATION_QUALITY_LIMIT", "实质含义错误未修复")
        item = kwargs["items"][0]
        advice = {"id": item["id"], "reason": "等义措辞建议", "category": "style"}
        expected_advice.append(advice)
        proposal = {
            "kind": "term",
            "key": "synthetic",
            "value": "合成译名",
            "evidence": [
                {"source_id": kwargs["source_id"], "segment_id": item["id"], "quote": item["text"]}
            ],
        }
        knowledge = propose_items(
            kwargs["knowledge_items"],
            [proposal],
            {kwargs["source_id"]: {item["id"]: item["text"]}},
            kwargs["group_audio_ids"],
            kwargs["visibility_sequence"],
        )
        memory = [
            {key: value[key] for key in ("kind", "key", "value", "evidence")} for value in knowledge
        ]
        return AgentTranslationResult(
            {item["id"]: "已审校译文" for item in kwargs["items"]},
            "zh",
            3,
            {},
            memory,
            {
                "passed": result_kind == "suggestions",
                "review_rounds": 1,
                "suggestions": [advice],
                "suggestion_count": 1,
                "suggestions_truncated": False,
            },
            knowledge_items=knowledge,
        )

    monkeypatch.setattr("app.adapters.agent_translation.translate", translate)
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        pid, aid, document = await setup(client)
        group = await create_group(client, pid, audio_ids=[aid])
        branch_url = f"/api/v1/projects/{pid}/audio-groups/{group['id']}/knowledge/branches"
        created = (await client.post(branch_url, json={"name": "合成测试"})).json()
        nodes = [deepcopy(node) for node in document["nodes"] if node["id"] != "raw"]
        edges = [deepcopy(edge) for edge in document["edges"] if edge["target"] != "raw"]
        next(node for node in nodes if node["id"] == "input")["config"] = {"group_id": group["id"]}
        next(node for node in nodes if node["id"] == "llm1")["type"] = "agent_translate"
        next(node for node in nodes if node["id"] == "output")["config"] = {"format": "srt"}
        nodes.append(
            {
                "id": "knowledge",
                "type": "group_knowledge",
                "config": {
                    "group_id": group["id"],
                    "branch_id": created["branch"]["id"],
                    "version_id": created["version"]["id"],
                },
            }
        )
        edges.append(
            {
                "id": "knowledge-agent",
                "source": "knowledge",
                "source_port": "group_knowledge",
                "target": "llm1",
                "target_port": "group_knowledge",
            }
        )
        document = await save(client, pid, document, nodes, edges)
        run = await start(client, app, pid, aid, document, source_node_id="input")
        record = next(node for node in run.nodes if node.node_id == "llm1")
        output = next(node for node in run.nodes if node.node_id == "output")
        versions = KnowledgeStore(app.state.store).versions(
            pid, group["id"], created["branch"]["id"]
        )
        if result_kind == "suggestions":
            assert run.status.value == "completed" and record.status.value == "completed"
            assert record.agent_report["stage"] == "completed"
            assert record.agent_report["suggestions"] == expected_advice
            assert record.agent_report["suggestion_count"] == 1
            assert record.agent_report["suggestions_truncated"] is False
            downloaded = await client.get(output.artifact.download_url)
            assert downloaded.status_code == 200 and "已审校译文" in downloaded.text
            assert "-->" in downloaded.text and len(versions) == 2
            assert run.knowledge_publications["llm1"]
            assert created["version"]["id"] in {version.id for version in versions}
        else:
            assert run.status.value == "failed" and record.status.value == "failed"
            assert record.error.type == "AGENT_TRANSLATION_QUALITY_LIMIT"
            assert record.artifact is None and record.checkpoint is None
            assert record.agent_report is None and output.artifact is None
            assert not run.knowledge_publications and len(versions) == 1
            artifact = app.state.store.workflow_artifact_path(
                pid, aid, run.id, "llm1", "transcript.json"
            )
            assert not artifact.exists()


def test_optional_advice_boundary_preserves_old_success_and_rejects_invalid_summaries():
    from app.nodes.agent_translate import _review_advice

    assert _review_advice({"review_rounds": 1}, {"a"}) == {}
    assert _review_advice({"passed": True}, {"a"}) == {}
    for summary in (
        {"passed": False},
        {"passed": 1},
        {"suggestions": [], "suggestion_count": 1, "suggestions_truncated": False},
        {
            "suggestions": [{"id": "unknown", "reason": "style", "category": "style"}],
            "suggestion_count": 1,
            "suggestions_truncated": False,
        },
    ):
        with pytest.raises(NodeExecutionError):
            _review_advice(summary, {"a"})
    suggestions = [{"id": "a", "reason": "style", "category": "style"}] * 100
    result = _review_advice(
        {
            "passed": True,
            "suggestions": suggestions,
            "suggestion_count": 101,
            "suggestions_truncated": True,
        },
        {"a"},
    )
    assert result["suggestion_count"] == 101 and len(result["suggestions"]) == 100
    json.dumps(result, ensure_ascii=False)


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "reply_kind", ["unchanged_references", "changed_reference", "missing_target", "review_failure"]
)
async def test_full_batch_repair_echo_only_publishes_after_final_review(
    tmp_path, monkeypatch, reply_kind
):
    import httpx
    from app.adapters import agent_translation as agent
    from app.domain.transcript import Segment, Transcript
    from app.storage.knowledge_store import KnowledgeStore

    from test_llm_translate_node import start

    calls = []

    async def transcribe(self, audio, project):
        return Transcript(
            project_id=project.id,
            stage="raw",
            language="ja",
            segments=[
                Segment(id=f"seg{index}", start=index, end=index + 0.5, source_text=f"原文{index}")
                for index in range(1, 41)
            ],
        )

    def handle(request):
        payload = json.loads(request.content)
        data = json.loads(payload["messages"][1]["content"])
        calls.append(data)
        stage = data["stage"]
        if stage == "analysis":
            value = {"action": "analyze"}
        elif stage == "translate":
            value = {
                "language": "zh",
                "translations": [
                    {"id": item["id"], "translation": "译文" + item["id"]} for item in data["items"]
                ],
            }
        elif stage == "review":
            reviewed = {item["id"]: item["translation"] for item in data["translations"]}
            passed = "seg36" not in reviewed or (
                reviewed["seg36"] == "修复译文seg36" and reply_kind != "review_failure"
            )
            value = {
                "passed": passed,
                "issues": []
                if passed
                else [{"id": "seg36", "category": "meaning", "reason": "synthetic meaning defect"}],
            }
        else:
            assert stage == "repair"
            assert {item["id"] for item in data["items"]} == {"seg36"}
            assert data["requested_ids"] == ["seg36"]
            assert {item["id"] for item in data["current_translations"]} == {"seg36"}
            references = deepcopy(data["reference_translations"])
            assert len(references) == 19 and all(item["id"] != "seg36" for item in references)
            if reply_kind == "changed_reference":
                references[0]["translation"] += " changed"
            value = {
                "language": "zh",
                "translations": [
                    *references,
                    *(
                        []
                        if reply_kind == "missing_target"
                        else [{"id": "seg36", "translation": "修复译文seg36"}]
                    ),
                ],
            }
        return httpx.Response(
            200, json={"choices": [{"message": {"content": json.dumps(value, ensure_ascii=False)}}]}
        )

    monkeypatch.setattr(MockASRProvider, "transcribe", transcribe)
    monkeypatch.setattr(
        agent,
        "_client",
        lambda: httpx.AsyncClient(transport=httpx.MockTransport(handle), trust_env=False),
    )
    app = create_app(tmp_path)
    app.state.jobs.delay_ms = 0
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        pid, aid, document = await setup(client)
        group = await create_group(client, pid, audio_ids=[aid])
        branch_url = f"/api/v1/projects/{pid}/audio-groups/{group['id']}/knowledge/branches"
        created = (await client.post(branch_url, json={"name": "synthetic-repair"})).json()
        nodes = [deepcopy(node) for node in document["nodes"] if node["id"] != "raw"]
        edges = [deepcopy(edge) for edge in document["edges"] if edge["target"] != "raw"]
        next(node for node in nodes if node["id"] == "input")["config"] = {"group_id": group["id"]}
        next(node for node in nodes if node["id"] == "llm1")["type"] = "agent_translate"
        next(node for node in nodes if node["id"] == "output")["config"] = {"format": "srt"}
        nodes.append(
            {
                "id": "knowledge",
                "type": "group_knowledge",
                "config": {
                    "group_id": group["id"],
                    "branch_id": created["branch"]["id"],
                    "version_id": created["version"]["id"],
                },
            }
        )
        edges.append(
            {
                "id": "knowledge-agent",
                "source": "knowledge",
                "source_port": "group_knowledge",
                "target": "llm1",
                "target_port": "group_knowledge",
            }
        )
        document = await save(client, pid, document, nodes, edges)
        run = await start(client, app, pid, aid, document, source_node_id="input")
        record = next(node for node in run.nodes if node.node_id == "llm1")
        output = next(node for node in run.nodes if node.node_id == "output")
        versions = KnowledgeStore(app.state.store).versions(
            pid, group["id"], created["branch"]["id"]
        )
        if reply_kind == "unchanged_references":
            assert run.status.value == "completed", record.error
            assert [call["stage"] for call in calls] == [
                "analysis",
                "translate",
                "review",
                "analysis",
                "translate",
                "review",
                "repair",
                "review",
            ]
            assert record.agent_report["request_count"] == 8
            transcript_path = app.state.store.workflow_artifact_path(
                pid, aid, run.id, "llm1", "transcript.json"
            )
            transcript = Transcript.model_validate_json(transcript_path.read_bytes())
            assert len(transcript.segments) == 40
            assert all(
                segment.translated_text
                == ("修复译文seg36" if segment.id == "seg36" else "译文" + segment.id)
                for segment in transcript.segments
            )
            download = await client.get(output.artifact.download_url)
            assert download.status_code == 200 and "修复译文seg36" in download.text
            assert (
                "-->" in download.text and run.knowledge_publications["llm1"] and len(versions) == 2
            )
        else:
            assert run.status.value == "failed" and record.status.value == "failed"
            assert record.artifact is None and record.checkpoint is None and output.artifact is None
            assert not run.knowledge_publications and len(versions) == 1
            assert not app.state.store.workflow_artifact_path(
                pid, aid, run.id, "llm1", "transcript.json"
            ).exists()
