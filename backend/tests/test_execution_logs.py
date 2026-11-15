import asyncio
import base64
import json
from types import SimpleNamespace

import pytest
from app.application.execution_logging import bind_node, bind_run, emit, register_secrets, span
from app.domain.execution_logs import ExecutionLogPolicy
from app.storage.execution_log_store import ExecutionLogError, ExecutionLogStore


def setup_logs(tmp_path, *, content=False, policy=True):
    run = SimpleNamespace(
        id="wfr_" + "a" * 32,
        project_id="p",
        audio_id="a",
        batch_id=None,
        batch_source_sequence=None,
        batch_item_sequence=None,
        status="running",
        execution_log_policy=ExecutionLogPolicy(content_enabled=content) if policy else None,
        cancel_requested=False,
        error=None,
        nodes=[],
    )
    projects = SimpleNamespace(workflow_run_dir=lambda *args: tmp_path)
    logs = ExecutionLogStore(projects)
    return run, logs, logs.writer(run)


def test_content_metadata_secret_and_pagination(tmp_path):
    run, logs, writer = setup_logs(tmp_path, content=True)
    secret = "test-KEY-a+b/123"
    with bind_run(writer), bind_node("node", "llm_translation"):
        register_secrets(secret)
        for number in range(5):
            with span("request", attempt=number + 1, stage="translate"):
                emit(
                    "request.response",
                    body={
                        "text": secret
                        + " "
                        + base64.b64encode(secret.encode()).decode()
                        + " https://host/path?signature=private"
                    },
                    usage={"prompt_tokens": 7},
                    unknown="must not be captured",
                    http_status=200,
                )
    records, meta = logs.snapshot(run)
    text = json.dumps(records)
    assert secret not in text and "signature=private" not in text
    assert "unknown" not in text
    assert records[1]["data"]["usage"]["prompt_tokens"] == 7
    assert records[1]["parent_call_id"] is None
    assert records[1]["node_id"] == "node"
    assert meta["last_seq"] == 15
    latest = logs.page(run, limit=3)
    assert [item["seq"] for item in latest["events"]] == [13, 14, 15]
    assert all("body" not in item for item in latest["events"])
    previous = logs.page(run, limit=3, before_seq=latest["next_before_seq"])
    assert [item["seq"] for item in previous["events"]] == [10, 11, 12]
    assert logs.page(run, after_seq=0, level="error")["next_after_seq"] == 15


def test_default_content_off_legacy_and_context_reset(tmp_path):
    run, logs, writer = setup_logs(tmp_path)
    with bind_run(writer):
        emit("request.started", body="business text")
    emit("request.finished")
    records, _ = logs.snapshot(run)
    assert len(records) == 1 and "body" not in records[0]
    run.execution_log_policy = None
    before = list(tmp_path.iterdir())
    assert logs.page(run)["integrity"] == "legacy"
    assert list(tmp_path.iterdir()) == before


def test_tail_sealed_restart_and_middle_corruption(tmp_path):
    run, logs, writer = setup_logs(tmp_path)
    writer.emit("request.started")
    path = tmp_path / "logs" / "000001.jsonl"
    with path.open("ab") as stream:
        stream.write(b'{"seq":')
    original = path.read_bytes()
    restarted = ExecutionLogStore(logs.projects)
    restarted.writer(run).emit("run.interrupted")
    assert path.read_bytes() == original
    records, meta = restarted.snapshot(run)
    assert [item["seq"] for item in records] == [1, 2, 3]
    assert records[1]["event"] == "log.tail_recovered"
    assert meta["integrity"] == "recovered_tail"
    path.write_bytes(b"broken\n" + original)
    with pytest.raises(ExecutionLogError, match="损坏"):
        restarted.snapshot(run)


def test_cancel_span_and_nonfatal_io(tmp_path, monkeypatch):
    run, logs, writer = setup_logs(tmp_path)
    with bind_run(writer), pytest.raises(asyncio.CancelledError):
        with span("request"):
            raise asyncio.CancelledError()
    records, _ = logs.snapshot(run)
    assert records[-1]["data"]["outcome"] == "cancelled"
    monkeypatch.setattr(writer, "_meta", lambda: (_ for _ in ()).throw(OSError("disk full")))
    assert writer.emit("request.response") is None
    assert writer.write_error


def test_segment_rotation_capacity_and_symlink(tmp_path, monkeypatch):
    import app.storage.execution_log_store as module

    run, logs, writer = setup_logs(tmp_path)
    monkeypatch.setattr(module, "SEGMENT_BYTES", 600)
    writer.emit("request.started")
    writer.emit("request.finished")
    assert (tmp_path / "logs" / "000002.jsonl").exists()
    monkeypatch.setattr(
        module, "RUN_BYTES", module.EVENT_BYTES + module.CONTROL_RESERVE + writer.total - 1
    )
    assert writer.emit("request.started") is None
    assert writer.truncated
    assert writer.emit("request.finished") is None
    records, _ = logs.snapshot(run)
    markers = [item for item in records if item["event"] == "log.limit_reached"]
    assert len(markers) == 1
    assert markers[0]["data"] == {"reason": "run_bytes", "truncated": True, "events_lost": 1}
    restarted = ExecutionLogStore(logs.projects)
    writer = restarted.writer(run)
    assert writer.emit("request.started") is None
    assert writer.emit("run.cancelled") is not None
    records, _ = restarted.snapshot(run)
    assert sum(item["event"] == "log.limit_reached" for item in records) == 1
    assert records[-1]["data"]["truncated"] and records[-1]["data"]["events_lost"] == 3
    try:
        link = tmp_path / "linked"
        link.symlink_to(tmp_path / "logs", target_is_directory=True)
    except OSError:
        return  # Windows developer mode/admin is required for symlink creation.
    with pytest.raises(ExecutionLogError):
        module._safe_path(link)


@pytest.mark.asyncio
async def test_log_api_policy_freeze_download_and_legacy(tmp_path):
    from app.main import create_app
    from httpx import ASGITransport, AsyncClient

    from test_settings import save_body
    from test_workflow import create_project, get_default_workflow

    app = create_app(tmp_path)
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        pid, aid = await create_project(client)
        document = await get_default_workflow(client, pid)
        await app.state.jobs.semaphore.acquire()
        try:
            started = await client.post(
                f"/api/v1/projects/{pid}/audios/{aid}/workflow-runs",
                json={"workflow_revision": document["workflow_revision"]},
            )
            assert started.status_code == 202, started.text
            rid = started.json()["id"]
            url = f"/api/v1/projects/{pid}/audios/{aid}/workflow-runs/{rid}"
            settings = (await client.get("/api/v1/settings")).json()
            body = save_body(settings)
            body["global"]["execution_log_content_enabled"] = True
            body["global"]["execution_log_level"] = "debug"
            assert (await client.put("/api/v1/settings", json=body)).status_code == 200
            frozen = app.state.store.load_workflow_run(pid, aid, rid)
            assert not frozen.execution_log_policy.content_enabled
            assert frozen.execution_log_policy.level == "info"
            assert (await client.get(url + "/logs?after_seq=0&before_seq=1")).status_code == 422
        finally:
            app.state.jobs.semaphore.release()
        await asyncio.gather(*list(app.state.jobs.tasks.values()))
        result = await client.get(url + "/logs?limit=2")
        assert result.status_code == 200, result.text
        page = result.json()
        assert page["complete"] and page["available"]
        assert page["events"][-1]["event"] == "run.completed"
        assert page["policy"] == {"level": "info", "content_enabled": False}
        detail = await client.get(url + f"/logs/{page['last_seq']}")
        assert detail.json()["event"] == "run.completed"
        download = await client.get(url + "/logs/download")
        assert download.status_code == 200
        assert len(download.text.splitlines()) == page["last_seq"]
        assert (await client.get(url + "/logs/999999")).status_code == 404
        path = app.state.store.workflow_run_dir(pid, aid, rid) / "run.json"
        raw = json.loads(path.read_text(encoding="utf-8"))
        raw.pop("execution_log_policy")
        original = json.dumps(raw).encode()
        path.write_bytes(original)
        legacy = (await client.get(url + "/logs")).json()
        assert not legacy["available"] and legacy["integrity"] == "legacy"
        assert path.read_bytes() == original


@pytest.mark.asyncio
async def test_batch_policy_freeze(tmp_path):
    from app.main import create_app
    from httpx import ASGITransport, AsyncClient

    from test_batches import setup, submit
    from test_settings import save_body

    app = create_app(tmp_path)
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        pid, aids, document = await setup(client, 2)
        await app.state.jobs.semaphore.acquire()
        try:
            batch = await submit(client, pid, aids, document)
            saved = app.state.batches.get(pid, batch["id"])
            assert saved.execution_log_policy.level == "info"
            settings = (await client.get("/api/v1/settings")).json()
            body = save_body(settings)
            body["global"]["execution_log_level"] = "error"
            body["global"]["execution_log_content_enabled"] = True
            assert (await client.put("/api/v1/settings", json=body)).status_code == 200
        finally:
            app.state.jobs.semaphore.release()
        while app.state.batches.workers:
            await asyncio.gather(*list(app.state.batches.workers))
        completed = app.state.batches.get(pid, batch["id"])
        for item in completed.items:
            run = app.state.store.load_workflow_run(pid, item.audio_id, item.run_id)
            assert run.execution_log_policy == completed.execution_log_policy
            records, _ = app.state.store.execution_logs.snapshot(run)
            assert all(record["batch_id"] == completed.id for record in records)
        # A policy-less historical batch remains byte-for-byte unchanged when
        # its first retry captures today's policy in the new batch only.
        completed.execution_log_policy = None
        completed.items[0].status = "failed"
        completed.status = "partial"
        app.state.batches.store.save(completed)
        original_path = app.state.batches.store.path(pid, completed.id)
        original_bytes = original_path.read_bytes()
        retried = await app.state.batches.create(
            pid, None, None, "retry-legacy-policy", retry=completed
        )
        assert retried.execution_log_policy.level == "error"
        assert retried.execution_log_policy.content_enabled
        assert original_path.read_bytes() == original_bytes
        while app.state.batches.workers:
            await asyncio.gather(*list(app.state.batches.workers))


def test_handled_failure_span_nested_association(tmp_path):
    run, logs, writer = setup_logs(tmp_path)
    with bind_run(writer), span("stage", stage="analysis") as stage:
        with span("request") as request:
            request.update(outcome="failed", error_code="HTTP_429", http_status=429)
            emit("request.response", usage={"total_tokens": 12})
    records, _ = logs.snapshot(run)
    finished = next(item for item in records if item["event"] == "request.finished")
    assert finished["level"] == "error"
    assert finished["data"]["outcome"] == "failed"
    assert finished["parent_call_id"] == stage.call_id
    assert finished["call_id"] == request.call_id
    assert records[2]["data"]["usage"]["total_tokens"] == 12


def test_diagnostic_key_safety_and_actual_byte_limit(tmp_path):
    import app.storage.execution_log_store as module

    run, logs, writer = setup_logs(tmp_path, content=True)
    secret = "credential-in-dict-key"
    writer.register_secrets(secret)
    writer.emit("request.response", body={secret: "业务" * 40000, "authorization": "private"})
    records, meta = logs.snapshot(run)
    record = records[0]
    raw = json.dumps(record, ensure_ascii=False)
    assert secret not in raw and "private" not in raw
    assert record["content_truncated"] and meta["truncated"]
    assert len(json.dumps(record["body"], ensure_ascii=False).encode()) <= module.BODY_BYTES


def test_empty_filtered_scan_advances_and_fault_is_sticky(tmp_path, monkeypatch):
    import app.storage.execution_log_store as module

    run, logs, writer = setup_logs(tmp_path)
    for _ in range(5):
        writer.emit("request.response")
    monkeypatch.setattr(module, "SCAN_EVENTS", 2)
    page = logs.page(run, after_seq=0, level="error")
    assert page["events"] == [] and page["next_after_seq"] == 2 and page["has_more"]
    original = writer._meta
    monkeypatch.setattr(writer, "_meta", lambda: (_ for _ in ()).throw(OSError("disk full")))
    writer.emit("request.response")
    monkeypatch.setattr(writer, "_meta", original)
    writer.emit("run.failed")
    assert logs.snapshot(run)[1]["write_error"]
    restarted = ExecutionLogStore(logs.projects)
    assert restarted.snapshot(run)[1]["write_error"]


@pytest.mark.asyncio
async def test_concurrent_contexts_do_not_mix_secrets_or_events(tmp_path):
    left = tmp_path / "left"
    right = tmp_path / "right"
    left.mkdir()
    right.mkdir()
    first, first_logs, first_writer = setup_logs(left, content=True)
    second, second_logs, second_writer = setup_logs(right, content=True)

    async def write(writer, identity, secret):
        with bind_run(writer), bind_node(identity):
            register_secrets(secret)
            with span("request"):
                await asyncio.sleep(0)
                emit("request.response", body=secret)

    await asyncio.gather(
        write(first_writer, "left", "secret-one"), write(second_writer, "right", "secret-two")
    )
    first_records, _ = first_logs.snapshot(first)
    second_records, _ = second_logs.snapshot(second)
    assert {item["node_id"] for item in first_records} == {"left"}
    assert {item["node_id"] for item in second_records} == {"right"}
    assert "secret-one" not in json.dumps(first_records)
    assert "secret-two" not in json.dumps(second_records)


def test_application_registered_secret_redaction_and_rotation(tmp_path):
    from logging.handlers import RotatingFileHandler

    from app.logging_utils import configure_logging, redact_secrets

    _, _, writer = setup_logs(tmp_path)
    with bind_run(writer):
        register_secrets("plain-credential-test")
        assert "plain-credential-test" not in redact_secrets("failure plain-credential-test")
        assert "signature=private" not in redact_secrets("https://remote/audio?signature=private")
    logger = configure_logging("INFO", tmp_path)
    file_handler = next(
        handler for handler in logger.handlers if isinstance(handler, RotatingFileHandler)
    )
    assert file_handler.maxBytes == 10 * 1024 * 1024 and file_handler.backupCount == 3


def test_metadata_corruption_and_unsealed_middle_tail_are_explicit(tmp_path):
    run, logs, writer = setup_logs(tmp_path)
    writer.emit("request.started")
    metadata_path = tmp_path / "logs" / "metadata.json"
    metadata = json.loads(metadata_path.read_text(encoding="utf-8"))
    metadata["integrity"] = {"corrupt": True}
    metadata_path.write_text(json.dumps(metadata), encoding="utf-8")
    with pytest.raises(ExecutionLogError):
        logs.snapshot(run)
    metadata["integrity"] = "ok"
    metadata_path.write_text(json.dumps(metadata), encoding="utf-8")
    first = tmp_path / "logs" / "000001.jsonl"
    original = first.read_bytes()
    record = json.loads(original)
    record["seq"] = 2
    with first.open("ab") as stream:
        stream.write(b"half-line")
    (tmp_path / "logs" / "000002.jsonl").write_text(json.dumps(record) + "\n", encoding="utf-8")
    with pytest.raises(ExecutionLogError):
        logs.snapshot(run)
    assert ExecutionLogStore(logs.projects).writer(run).emit("run.interrupted") is None


def test_completed_history_writer_cache_is_bounded(tmp_path):
    from copy import copy

    run, logs, _ = setup_logs(tmp_path)
    run.status = "completed"
    for index in range(100):
        history = copy(run)
        history.id = f"wfr_{index:032x}"
        logs.writer(history)
    assert len(logs.writers) <= 33  # One live run plus at most 32 history writers.


def test_safe_exception_report_omits_message_and_source_lines(caplog):
    import logging

    from app.logging_utils import log_exception_metadata

    try:
        raise RuntimeError("unregistered business subtitle and unknown secret")
    except RuntimeError as error:
        log_exception_metadata(
            logging.getLogger("voicetransl.test"),
            error,
            project_id="project",
            run_id="run",
            node_id="node",
        )
    assert "RuntimeError" in caplog.text and "test_execution_logs.py:" in caplog.text
    assert "business subtitle" not in caplog.text and "unknown secret" not in caplog.text


def test_restart_prime_records_only_actual_interrupted_nodes(tmp_path):
    from copy import deepcopy

    run, logs, writer = setup_logs(tmp_path)
    completed = SimpleNamespace(
        node_id="complete",
        node_type="mock",
        status="completed",
        execution_kind="executed",
        reused_from=None,
        error=None,
    )
    active = SimpleNamespace(
        node_id="active",
        node_type="mock",
        status="running",
        execution_kind="executed",
        reused_from=None,
        error=None,
    )
    run.nodes = [completed, active]
    writer.observe(run, created=True)
    before, _ = logs.snapshot(run)
    restarted = ExecutionLogStore(logs.projects)
    next_run = deepcopy(run)
    next_writer = restarted.writer(next_run)
    next_writer.prime(next_run)
    next_run.status = "interrupted"
    next_run.nodes[1].status = "interrupted"
    next_writer.observe(next_run)
    after, _ = restarted.snapshot(next_run)
    appended = after[len(before) :]
    assert [item["event"] for item in appended] == ["node.interrupted", "run.interrupted"]
    assert appended[0]["node_id"] == "active"


@pytest.mark.parametrize("filename", ["000001.jsonl", "metadata.json"])
@pytest.mark.parametrize("operation", ["read", "write"])
def test_real_hardlinked_log_files_reject_read_and_write_without_external_changes(
    tmp_path, filename, operation
):
    import os

    run_root = tmp_path / "run"
    run_root.mkdir()
    run, logs, writer = setup_logs(run_root)
    assert writer.emit("request.started") == 1
    target = run_root / "logs" / filename
    outside = tmp_path / f"outside-{filename}"
    original = target.read_bytes()
    outside.write_bytes(original)
    target.unlink()
    os.link(outside, target)
    assert target.stat().st_nlink == 2

    if operation == "read":
        with pytest.raises(ExecutionLogError) as error:
            logs.snapshot(run)
        assert error.value.code == "RUN_LOG_UNSAFE_PATH"
    else:
        assert writer.emit("request.finished") is None
        assert writer.write_error
    assert outside.read_bytes() == original
    assert target.read_bytes() == original


@pytest.mark.parametrize(
    "value,expected",
    [
        ("https://api.example.com", "https://api.example.com"),
        ("http://127.0.0.1:19701/", "http://127.0.0.1:19701"),
        ("ws://localhost:19702", "ws://localhost:19702"),
        ("wss://[2001:db8::1]:443/", "wss://[2001:db8::1]:443"),
        ("http://[::1]:8000", "http://[::1]:8000"),
        ("http://[::1]invalid", None),
        ("https://user:password@example.com", None),
        ("https://example.com?signature=private", None),
        ("https://example.com/path", None),
        ("https://example.com/#private", None),
        ("https://example.com:", None),
        ("https://example.com:65536", None),
        ("https://bad_host.example.com", None),
        ("http://999.1.1.1", None),
        ("file://localhost", None),
        (" https://example.com", None),
    ],
)
def test_service_origin_retains_only_valid_origin(tmp_path, value, expected):
    run, logs, writer = setup_logs(tmp_path)
    writer.emit("request.started", service_origin=value)
    records, _ = logs.snapshot(run)
    assert records[0]["data"]["service_origin"] == expected


def test_service_origin_still_redacts_registered_host_secrets_and_other_urls(tmp_path):
    run, logs, writer = setup_logs(tmp_path, content=True)
    writer.register_secrets("host-secret")
    writer.emit(
        "request.started",
        service_origin="https://host-secret.example.com:443",
        model="https://other.example.com/path",
        body="https://other.example.com?signature=private",
    )
    records, _ = logs.snapshot(run)
    record = records[0]
    assert record["data"]["service_origin"] == "https://[REDACTED].example.com:443"
    assert record["data"]["model"] == "[URL REMOVED]"
    assert record["body"] == "[URL REMOVED]"
    assert "host-secret" not in json.dumps(record)


@pytest.mark.asyncio
async def test_metadata_only_download_exposes_capacity_loss(tmp_path, monkeypatch):
    import app.storage.execution_log_store as module
    from app.main import create_app
    from httpx import ASGITransport, AsyncClient

    from test_workflow import create_project, get_default_workflow

    app = create_app(tmp_path)
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        pid, aid = await create_project(client)
        document = await get_default_workflow(client, pid)
        await app.state.jobs.semaphore.acquire()
        try:
            response = await client.post(
                f"/api/v1/projects/{pid}/audios/{aid}/workflow-runs",
                json={"workflow_revision": document["workflow_revision"]},
            )
            assert response.status_code == 202
            rid = response.json()["id"]
            run = app.state.store.load_workflow_run(pid, aid, rid)
            writer = app.state.store.execution_logs.writer(run)
            monkeypatch.setattr(
                module, "RUN_BYTES", module.EVENT_BYTES + module.CONTROL_RESERVE + writer.total - 1
            )
            assert writer.emit("request.started") is None
        finally:
            app.state.jobs.semaphore.release()
        await asyncio.gather(*list(app.state.jobs.tasks.values()))
        download = await client.get(
            f"/api/v1/projects/{pid}/audios/{aid}/workflow-runs/{rid}/logs/download"
        )
        assert download.status_code == 200
        events = [json.loads(line) for line in download.text.splitlines()]
        assert sum(item["event"] == "log.limit_reached" for item in events) == 1
        assert events[-1]["event"] == "run.completed"
        assert events[-1]["data"]["truncated"] and events[-1]["data"]["events_lost"] >= 1
        assert all("body" not in item for item in events)


def test_terminal_event_retains_io_loss_count(tmp_path, monkeypatch):
    run, logs, writer = setup_logs(tmp_path)
    writer.emit("request.started")
    original_root = writer.root
    monkeypatch.setattr(writer, "root", lambda: (_ for _ in ()).throw(OSError("disk unavailable")))
    assert writer.emit("request.response") is None
    monkeypatch.setattr(writer, "root", original_root)
    assert writer.emit("run.failed") is not None
    records, meta = logs.snapshot(run)
    assert records[-1]["data"]["events_lost"] == 1
    assert meta["write_error"]


def test_suggestion_count_is_generic_bounded_metadata_not_diagnostic_text(tmp_path):
    run, logs, writer = setup_logs(tmp_path)
    writer.emit("review.completed", suggestion_count=2, body={"suggestions": "business text"})
    writer.emit("review.completed", suggestion_count="business text")
    records, _ = logs.snapshot(run)
    assert records[0]["data"]["suggestion_count"] == 2
    assert "body" not in records[0]
    assert records[1]["data"]["suggestion_count"] is None
