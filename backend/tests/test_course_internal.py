"""Course-only boundary and crash/replay contracts using synthetic media."""

import asyncio
import hashlib

import pytest
from app.main import create_app
from httpx import ASGITransport, AsyncClient
from starlette.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from test_workflow import tiny_wav

TOKEN = "course-tests-012345678901234567890123456789"
PID = "prj_course"
AID = "aud_course"
GID = "grp_" + "a" * 32


@pytest.fixture
def course(tmp_path, monkeypatch):
    monkeypatch.setenv("VOICETRANSL_INTERNAL_TOKEN", TOKEN)
    return create_app(data_dir=tmp_path)


@pytest.mark.asyncio
async def test_auth_covers_every_api_and_internal(course):
    async with AsyncClient(transport=ASGITransport(app=course), base_url="http://test") as client:
        for path in (
            "/api/v1/health",
            "/api/v1/capabilities",
            "/api/unknown",
            "/internal/v1/projects/x",
        ):
            assert (await client.get(path)).status_code == 401
            assert (
                await client.get(path, headers={"Authorization": "Bearer wrong"})
            ).status_code == 401
        assert (
            await client.get("/api/v1/health", headers={"Authorization": f"Bearer {TOKEN}"})
        ).status_code == 200


def test_websocket_cannot_bypass_course_auth(course):
    with TestClient(course) as client:
        with pytest.raises(WebSocketDisconnect):
            with client.websocket_connect(
                "/api/v1/projects/prj_course/events", headers={"Authorization": f"Bearer {TOKEN}"}
            ):
                pass


@pytest.mark.asyncio
async def test_standalone_hides_internal(tmp_path, monkeypatch):
    monkeypatch.delenv("VOICETRANSL_INTERNAL_TOKEN", raising=False)
    app = create_app(data_dir=tmp_path)
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        assert (await client.get("/api/v1/health")).status_code == 200
        assert (
            await client.put("/internal/v1/projects/a", json={"name": "a", "revision": 1})
        ).status_code == 404


async def prepare(client):
    project = {"name": "课程合成音频", "revision": 1}
    assert (await client.put(f"/internal/v1/projects/{PID}", json=project)).status_code == 200
    data = tiny_wav()
    upload = {"source_language": "ja", "sha256": hashlib.sha256(data).hexdigest()}
    for _ in range(2):
        result = await client.put(
            f"/internal/v1/projects/{PID}/audios/{AID}",
            data=upload,
            files={"file": ("test.wav", data, "audio/wav")},
        )
        assert result.status_code == 200, result.text
    group = {
        "name": "测试",
        "audio_ids": [AID],
        "background": "",
        "mode": "independent",
        "revision": 1,
    }
    for _ in range(2):
        result = await client.put(f"/internal/v1/projects/{PID}/groups/{GID}", json=group)
        assert result.status_code == 200, result.text
    caps = (await client.get("/api/v1/capabilities")).json()
    graph = {"schema_version": "4.0", **caps["workflow"]["default_graph"]}
    result = await client.put(
        "/internal/v1/templates/tpl_course/workflow", json={**graph, "expected_revision": 0}
    )
    assert result.status_code == 200, result.text
    return graph


@pytest.mark.asyncio
async def test_mirrors_and_execution_replay(course):
    async with AsyncClient(
        transport=ASGITransport(app=course),
        base_url="http://test",
        headers={"Authorization": f"Bearer {TOKEN}"},
    ) as client:
        graph = await prepare(client)
        source = next(n["id"] for n in graph["nodes"] if n["type"] == "audio_input")
        body = {
            "template_id": "tpl_course",
            "graph": graph,
            "bindings": {source: {"group_id": GID}},
            "expected_group_revisions": {GID: 1},
        }
        url = f"/internal/v1/projects/{PID}/executions/exe_course"
        first = await client.post(url, json=body)
        assert first.status_code == 202, first.text
        replay = await client.post(url, json=body)
        assert replay.status_code == 202, replay.text
        assert first.json()["batch_id"] == replay.json()["batch_id"]
        assert len(course.state.batches.store.list(PID)) == 1
        altered = {**body, "context_audio_id": "different"}
        assert (await client.post(url, json=altered)).status_code == 409
        assert (await client.get(url)).json()["batch_id"] == first.json()["batch_id"]
        # Queue completion is the original audio passthrough, no cloud calls.
        async with asyncio.timeout(10):
            while course.state.batches.get(PID, first.json()["batch_id"]).status in {
                "pending",
                "running",
                "cancelling",
            }:
                await asyncio.sleep(0.01)
        assert course.state.batches.get(PID, first.json()["batch_id"]).status == "completed"
    await course.state.batches.shutdown()
    await course.state.jobs.shutdown()


@pytest.mark.asyncio
async def test_conflicts_and_restricted_bindings(course):
    async with AsyncClient(
        transport=ASGITransport(app=course),
        base_url="http://test",
        headers={"Authorization": f"Bearer {TOKEN}"},
    ) as client:
        graph = await prepare(client)
        assert (
            await client.put(
                f"/internal/v1/projects/{PID}", json={"name": "different", "revision": 1}
            )
        ).status_code == 409
        group = {
            "name": "different",
            "audio_ids": [AID],
            "background": "",
            "mode": "independent",
            "revision": 1,
        }
        assert (
            await client.put(f"/internal/v1/projects/{PID}/groups/{GID}", json=group)
        ).status_code == 409
        source = next(n["id"] for n in graph["nodes"] if n["type"] == "audio_input")
        body = {
            "template_id": "tpl_course",
            "graph": graph,
            "bindings": {source: {"context": "injected"}},
            "expected_group_revisions": {GID: 1},
        }
        result = await client.post(f"/internal/v1/projects/{PID}/executions/exe_bad", json=body)
        assert result.status_code == 422, result.text
        body["bindings"] = {source: {"group_id": GID}}
        body["expected_group_revisions"] = {GID: 2}
        result = await client.post(
            f"/internal/v1/projects/{PID}/executions/exe_revision", json=body
        )
        assert result.status_code == 409, result.text


@pytest.mark.asyncio
async def test_frozen_template_credentials_are_rebound_without_cloud_calls(course, monkeypatch):
    from app.storage.secret_store import SecretStore

    from test_inline_credentials import KEY_A, KEY_B, config_of, graph, update_body

    async with AsyncClient(
        transport=ASGITransport(app=course),
        base_url="http://test",
        headers={"Authorization": f"Bearer {TOKEN}"},
    ) as client:
        await prepare(client)
        document = (await client.get("/internal/v1/templates/tpl_course/workflow")).json()
        result = await client.put(
            "/internal/v1/templates/tpl_course/workflow", json=graph(document)
        )
        assert result.status_code == 200, result.text
        key_body = update_body(result.json())
        saved = await client.put("/internal/v1/templates/tpl_course/workflow", json=key_body)
        assert saved.status_code == 200, saved.text
        assert KEY_A not in saved.text
        published = saved.json()
        source_ref = config_of(published)["credential_ref"]
        newer = await client.put(
            "/internal/v1/templates/tpl_course/workflow",
            json=update_body(published, key=KEY_B, request_id="second-key"),
        )
        assert newer.status_code == 200, newer.text
        # Stop immediately after the existing BatchManager froze credentials;
        # this tests materialization without invoking a network adapter.
        observed = {}
        original = course.state.batches.create

        async def capture(*args, **kwargs):
            document = course.state.store.load_workflow(PID)
            observed["ref"] = config_of(document.model_dump(mode="json"))["credential_ref"]
            raise RuntimeError("BATCH_STOPPING")

        monkeypatch.setattr(course.state.batches, "create", capture)
        frozen = {"schema_version": "4.0", "nodes": published["nodes"], "edges": published["edges"]}
        body = {
            "template_id": "tpl_course",
            "graph": frozen,
            "bindings": {"input": {"group_id": GID}},
            "expected_group_revisions": {GID: 1},
        }
        response = await client.post(f"/internal/v1/projects/{PID}/executions/exe_keys", json=body)
        assert response.status_code == 409, response.text
        rebound = observed["ref"]
        assert rebound != source_ref
        secrets = SecretStore(course.state.store.data_dir)
        assert secrets.read(PID, "cloud_connection", "asr_service", rebound) == KEY_A
        # A retry does not create a different secret version.
        assert (
            await client.post(f"/internal/v1/projects/{PID}/executions/exe_keys", json=body)
        ).status_code == 409
        assert observed["ref"] == rebound
        from app.storage.secret_store import SecretStoreError

        with pytest.raises(SecretStoreError):
            secrets.read("tpl_course", "cloud_connection", "asr_service", rebound)
        monkeypatch.setattr(course.state.batches, "create", original)
        assert KEY_A not in response.text and KEY_B not in response.text


@pytest.mark.asyncio
async def test_response_loss_reconciles_persisted_batch(course, monkeypatch):
    async with AsyncClient(
        transport=ASGITransport(app=course, raise_app_exceptions=False),
        base_url="http://test",
        headers={"Authorization": f"Bearer {TOKEN}"},
    ) as client:
        graph = await prepare(client)
        body = {
            "template_id": "tpl_course",
            "graph": graph,
            "bindings": {"input": {"group_id": GID}},
            "expected_group_revisions": {GID: 1},
        }
        original = course.state.batches.create

        async def lost(*args, **kwargs):
            await original(*args, **kwargs)
            raise OSError("simulated response loss after durable submission")

        monkeypatch.setattr(course.state.batches, "create", lost)
        url = f"/internal/v1/projects/{PID}/executions/exe_lost"
        assert (await client.post(url, json=body)).status_code == 500
        reconciled = await client.get(url)
        assert reconciled.status_code == 200
        replay = await client.post(url, json=body)
        assert replay.status_code == 202, replay.text
        assert replay.json()["batch_id"] == reconciled.json()["batch_id"]
        assert len(course.state.batches.store.list(PID)) == 1
    await course.state.batches.shutdown()
    await course.state.jobs.shutdown()


@pytest.mark.asyncio
async def test_restart_replays_original_interrupted_batch(course):
    async with AsyncClient(
        transport=ASGITransport(app=course),
        base_url="http://test",
        headers={"Authorization": f"Bearer {TOKEN}"},
    ) as client:
        graph = await prepare(client)
        body = {
            "template_id": "tpl_course",
            "graph": graph,
            "bindings": {"input": {"group_id": GID}},
            "expected_group_revisions": {GID: 1},
        }
        url = f"/internal/v1/projects/{PID}/executions/exe_restart"
        result = await client.post(url, json=body)
        assert result.status_code == 202, result.text
    await course.state.batches.shutdown()
    await course.state.jobs.shutdown()
    batch = course.state.batches.store.list(PID)[0]
    batch.status = "running"
    batch.items[0].status = "running"
    course.state.batches.store.save(batch)
    restarted = create_app(data_dir=course.state.store.data_dir)
    async with restarted.router.lifespan_context(restarted):
        async with AsyncClient(
            transport=ASGITransport(app=restarted),
            base_url="http://test",
            headers={"Authorization": f"Bearer {TOKEN}"},
        ) as client:
            replay = await client.post(url, json=body)
            assert replay.status_code == 202, replay.text
            assert replay.json()["batch_id"] == result.json()["batch_id"]
            assert replay.json()["batch"]["status"] == "interrupted"
            assert len(restarted.state.batches.store.list(PID)) == 1


@pytest.mark.asyncio
async def test_corrupt_committed_batch_blocks_duplicate_submission(course):
    async with AsyncClient(
        transport=ASGITransport(app=course),
        base_url="http://test",
        headers={"Authorization": f"Bearer {TOKEN}"},
    ) as client:
        graph = await prepare(client)
        body = {
            "template_id": "tpl_course",
            "graph": graph,
            "bindings": {"input": {"group_id": GID}},
            "expected_group_revisions": {GID: 1},
        }
        url = f"/internal/v1/projects/{PID}/executions/exe_corrupt"
        result = await client.post(url, json=body)
        assert result.status_code == 202
        await course.state.batches.shutdown()
        await course.state.jobs.shutdown()
        path = course.state.batches.store.path(PID, result.json()["batch_id"])
        path.write_text("{}", encoding="utf-8")
        replay = await client.post(url, json=body)
        assert replay.status_code == 503, replay.text
        assert len(list(path.parent.glob("bat_*.json"))) == 1


@pytest.mark.asyncio
async def test_obsolete_embedded_secret_never_journaled(course):
    async with AsyncClient(
        transport=ASGITransport(app=course),
        base_url="http://test",
        headers={"Authorization": f"Bearer {TOKEN}"},
    ) as client:
        graph = await prepare(client)
        graph["nodes"][0]["config"]["api_key"] = "forbidden-plaintext-secret"
        response = await client.post(
            f"/internal/v1/projects/{PID}/executions/exe_invalid",
            json={"template_id": "tpl_course", "graph": graph},
        )
        assert response.status_code == 422
        assert not (
            course.state.store.project_dir(PID) / "course-executions" / "exe_invalid.json"
        ).exists()
        for path in course.state.store.data_dir.rglob("*.json"):
            assert "forbidden-plaintext-secret" not in path.read_text(encoding="utf-8")
