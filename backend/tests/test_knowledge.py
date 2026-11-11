import asyncio
from copy import deepcopy
from dataclasses import replace

import pytest
from app.adapters.agent_translation import AgentTranslationResult
from app.domain.knowledge import KnowledgeVersion, propose_items, visible_items
from app.domain.node_execution import NodeExecutionError
from app.domain.node_registry import NODE_DEFINITIONS
from app.main import create_app
from app.storage.knowledge_store import KnowledgeNotFound, KnowledgeStore
from httpx import ASGITransport, AsyncClient

from test_agent_workflow import batch, save
from test_audio_groups import create_group, update
from test_batches import finished
from test_batches import setup as batch_setup
from test_llm_translate_node import setup
from test_workflow import tiny_wav


def proposal(source="a", value="Alice", **extra):
    return {
        "kind": "character",
        "key": "少女",
        "value": value,
        "evidence": [{"source_id": source, "segment_id": "s", "quote": "少女"}],
        **extra,
    }


def test_proposals_are_evidenced_idempotent_scoped_and_keep_revisions():
    sources = {"a": {"s": "少女说"}, "b": {"s": "少女答"}}
    first = propose_items([], [proposal()], sources, ["a", "b"], 1)
    assert propose_items(first, [proposal()], sources, ["a", "b"], 1) == first
    with pytest.raises(ValueError):
        propose_items(first, [proposal("b")], sources, ["a", "b"], 1)
    assert len(first) == 1
    revised = propose_items(
        first,
        [proposal("b", "Alicia", supersedes=[first[0]["id"]], certainty="inferred")],
        sources,
        ["a", "b"],
        2,
    )
    assert len(revised) == 2 and visible_items(revised, 1) == first
    with pytest.raises(ValueError):
        propose_items(first, [proposal(supersedes=["missing"])], sources, ["a"], 1)
    with pytest.raises(ValueError):
        propose_items(first, [{**proposal(), "id": "forged"}], sources, ["a"], 1)


@pytest.mark.asyncio
async def test_branch_api_genesis_immutable_and_group_order(tmp_path):
    app = create_app(tmp_path)
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        pid, aids, _ = await batch_setup(client)
        group = await create_group(client, pid, audio_ids=aids[:2])
        url = f"/api/v1/projects/{pid}/audio-groups/{group['id']}/knowledge/branches"
        response = await client.post(url, json={"name": "译本甲"})
        assert response.status_code == 201, response.text
        branch, version = response.json()["branch"], response.json()["version"]
        assert version["group_audio_ids"] == aids[:2] and version["items"] == []
        assert KnowledgeVersion.model_validate(version).id == version["id"]
        assert (await client.get(url)).json()["items"] == [branch]
        summary = (await client.get(url + f"/{branch['id']}/versions")).json()["items"][0]
        assert (
            summary["id"] == version["id"] and summary["item_count"] == 0 and "items" not in summary
        )
        knowledge = KnowledgeStore(app.state.store)
        version_path = knowledge.path(pid, group["id"], branch["id"], version["id"])
        before = version_path.read_bytes()
        response = await client.put(
            f"/api/v1/projects/{pid}/audio-groups/{group['id']}", json=update(group, audio_ids=aids)
        )
        assert response.status_code == 200
        knowledge.load(pid, group["id"], branch["id"], version["id"])
        group = response.json()
        await client.put(
            f"/api/v1/projects/{pid}/audio-groups/{group['id']}",
            json=update(group, audio_ids=list(reversed(aids))),
        )
        with pytest.raises(ValueError):
            knowledge.load(pid, group["id"], branch["id"], version["id"])
        assert version_path.read_bytes() == before


@pytest.mark.asyncio
async def test_uncommitted_branch_genesis_is_invisible_without_hiding_valid_branches(
    tmp_path, monkeypatch
):
    from app.storage import knowledge_store

    app = create_app(tmp_path)
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        pid, aids, _ = await batch_setup(client)
        group = await create_group(client, pid, audio_ids=aids)
        url = f"/api/v1/projects/{pid}/audio-groups/{group['id']}/knowledge/branches"
        valid = (await client.post(url, json={"name": "valid"})).json()["branch"]
        write = knowledge_store.atomic_write_json

        def fail_branch_commit(path, payload):
            if path.name == "branch.json":
                raise OSError("expected branch commit failure")
            return write(path, payload)

        monkeypatch.setattr(knowledge_store, "atomic_write_json", fail_branch_commit)
        failed = await client.post(url, json={"name": "uncommitted"})
        assert failed.status_code == 422
        knowledge = KnowledgeStore(app.state.store)
        directories = list(knowledge.root(pid, group["id"]).glob("kbr_*"))
        orphan = next(path for path in directories if path.name != valid["id"])
        assert list(orphan.glob("kbv_*.json")) and not (orphan / "branch.json").exists()
        response = await client.get(url)
        assert response.status_code == 200 and response.json()["items"] == [valid]
        assert (await client.get(url + f"/{orphan.name}/versions")).status_code == 404
        # Real corruption remains visible as an error rather than being skipped.
        (orphan / "branch.json").write_text("{}", encoding="utf-8")
        assert (await client.get(url)).status_code == 422


@pytest.mark.asyncio
async def test_continuous_publication_and_cross_batch_baseline(tmp_path, monkeypatch):
    app = create_app(tmp_path)
    app.state.jobs.delay_ms = 0
    seen = []

    async def translate(**kwargs):
        seen.append({"knowledge_items": deepcopy(kwargs["knowledge_items"])})
        item = kwargs["items"][0]
        proposal = {
            "kind": "term",
            "key": kwargs["source_id"],
            "value": "译名",
            "evidence": [
                {
                    "source_id": kwargs["source_id"],
                    "segment_id": item["id"],
                    "quote": item["text"][:5],
                }
            ],
        }
        sources = {kwargs["source_id"]: {i["id"]: i["text"] for i in kwargs["items"]}}
        knowledge = propose_items(
            kwargs["knowledge_items"],
            [proposal],
            sources,
            kwargs["group_audio_ids"],
            kwargs["visibility_sequence"],
        )
        memory = [{k: i[k] for k in ("kind", "key", "value", "evidence")} for i in knowledge]
        return AgentTranslationResult(
            {i["id"]: "translated" for i in kwargs["items"]},
            "en",
            3,
            {},
            memory,
            {"review_rounds": 1},
            knowledge_items=knowledge,
        )

    monkeypatch.setattr("app.adapters.agent_translation.translate", translate)
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        pid, aid, document = await setup(client)
        second = await client.post(
            f"/api/v1/projects/{pid}/audios",
            files={"file": ("second.wav", tiny_wav(), "audio/wav")},
            data={"source_language": "ja"},
        )
        second_aid = second.json()["audio"]["id"]
        group = await create_group(client, pid, audio_ids=[aid, second_aid], mode="continuous")
        url = f"/api/v1/projects/{pid}/audio-groups/{group['id']}/knowledge/branches"
        created = (await client.post(url, json={"name": "译本"})).json()
        nodes = deepcopy(document["nodes"])
        next(n for n in nodes if n["id"] == "input")["config"] = {"group_id": group["id"]}
        next(n for n in nodes if n["id"] == "llm1")["type"] = "agent_translate"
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
        edges = deepcopy(document["edges"])
        edges.append(
            {
                "id": "kb-agent",
                "source": "knowledge",
                "source_port": "group_knowledge",
                "target": "llm1",
                "target_port": "group_knowledge",
            }
        )
        document = await save(client, pid, document, nodes, edges)
        first = await batch(client, app, pid, document, "knowledge-first")
        run = app.state.store.load_workflow_run(pid, second_aid, first.items[1].run_id)
        publication = run.knowledge_publications["llm1"]
        knowledge = KnowledgeStore(app.state.store)
        version = knowledge.load(
            pid, group["id"], created["branch"]["id"], publication["version_id"]
        )
        assert len(version.items) == 2
        rerun = await client.post(
            f"/api/v1/projects/{pid}/audios/{second_aid}/workflow-runs",
            json={
                "request_id": "knowledge-output-rerun",
                "workflow_revision": document["workflow_revision"],
                "source_node_id": "input",
                "rerun": {"source_run_id": run.id, "from_node_id": "output"},
            },
        )
        assert rerun.status_code == 202, rerun.text
        await asyncio.gather(*app.state.jobs.tasks.values())
        rerun_run = app.state.store.load_workflow_run(pid, second_aid, rerun.json()["id"])
        assert rerun_run.status.value == "completed" and not rerun_run.knowledge_publications
        assert len(seen) == 2
        # Prepared versions without a completed matching owner are never visible.
        run.knowledge_publications = {}
        app.state.store.save_workflow_run(run)
        with pytest.raises(KnowledgeNotFound):
            knowledge.load(pid, group["id"], created["branch"]["id"], version.id)
        run.knowledge_publications = {"llm1": publication}
        app.state.store.save_workflow_run(run)
        next(n for n in nodes if n["id"] == "knowledge")["config"]["version_id"] = version.id
        document = await save(client, pid, document, nodes, edges)
        await batch(client, app, pid, document, "knowledge-second")
        assert [len(call["knowledge_items"]) for call in seen] == [0, 1, 1, 2]
        assert len(knowledge.versions(pid, group["id"], created["branch"]["id"])) == 5

        async def submit_failure(request_id):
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
            failed_run = app.state.store.load_workflow_run(pid, aid, result.items[0].run_id)
            assert not failed_run.knowledge_publications
            assert all(
                "knowledge_version" not in (record.agent_report or {})
                for record in failed_run.nodes
            )
            assert len(knowledge.versions(pid, group["id"], created["branch"]["id"])) == 5
            return failed_run

        async def fail_output(context):
            raise NodeExecutionError("EXPECTED_FAILURE", "测试下游失败")

        with monkeypatch.context() as scoped:
            scoped.setitem(
                NODE_DEFINITIONS,
                "text_output",
                replace(NODE_DEFINITIONS["text_output"], execute=fail_output),
            )
            failed_run = await submit_failure("knowledge-downstream-failure")
            assert failed_run.status.value == "partial"

        with monkeypatch.context() as scoped:

            def fail_write(self, project_id, value):
                raise OSError("expected publication failure")

            scoped.setattr(KnowledgeStore, "write_version", fail_write)
            failed_run = await submit_failure("knowledge-write-failure")
            assert failed_run.status.value == "failed"
        # Cancellation remains accepted after invisible files are prepared but
        # before the single completed run/publications commit.
        from app.application import workflow_memory

        prepare = workflow_memory.prepare_knowledge_publications
        entered, release = asyncio.Event(), asyncio.Event()

        async def pause_before_commit(store, active_run, cancel_event):
            result = await prepare(store, active_run, cancel_event)
            entered.set()
            await release.wait()
            return result

        monkeypatch.setattr(workflow_memory, "prepare_knowledge_publications", pause_before_commit)
        submitted = await client.post(
            f"/api/v1/projects/{pid}/batches",
            json={
                "workflow_revision": document["workflow_revision"],
                "target": {"kind": "source", "node_id": "input"},
                "request_id": "cancel-publication",
            },
        )
        assert submitted.status_code == 202
        await asyncio.wait_for(entered.wait(), 5)
        active = app.state.jobs.workflow_runs[(pid, aid)]
        assert active.status.value == "running"
        app.state.jobs.cancel_workflow(pid, aid, active.id, force=True)
        release.set()
        cancelled = await finished(app, pid, submitted.json()["id"])
        cancelled_run = app.state.store.load_workflow_run(pid, aid, cancelled.items[0].run_id)
        assert (
            cancelled_run.status.value == "cancelled" and not cancelled_run.knowledge_publications
        )
        assert all(
            "knowledge_version" not in (record.agent_report or {}) for record in cancelled_run.nodes
        )
        assert len(knowledge.versions(pid, group["id"], created["branch"]["id"])) == 5
    await app.state.jobs.shutdown()
    await app.state.batches.shutdown()
