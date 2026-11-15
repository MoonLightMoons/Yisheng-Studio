"""Java-owned business mirrors and immutable, idempotent execution submission.

This module is an internal adapter to the existing workflow engine, not a queue
or another business database. CourseAuthMiddleware is mandatory for these routes.
"""

import asyncio
import hashlib
import json
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Annotated

from fastapi import APIRouter, File, Form, HTTPException, Request, UploadFile
from fastapi import Path as ApiPath
from pydantic import BaseModel, ConfigDict, Field

from ..application.workflow_connections import ConnectionSnapshotError, credential_operation
from ..application.workflow_credentials import prepare_workflow_credentials
from ..domain.audio_group import AudioGroup, AudioGroupValues
from ..domain.job import Job
from ..domain.node_registry import NODE_DEFINITIONS
from ..domain.project import AudioAsset, Project, SourceAsset
from ..domain.workflow import normalize_workflow_graph, validate_workflow_graph
from ..storage.atomic import atomic_write_json
from ..storage.audio_group_store import AudioGroupStore
from ..storage.project_store import ProjectNotFound, SourceUploadTooLarge
from .batches import CanvasTarget, SourceTarget, _creation_error
from .capabilities import capabilities
from .routes import _language_form
from .workflow import WorkflowSaveRequest, WorkflowValidateRequest

router = APIRouter(prefix="/internal/v1")
SafeId = Annotated[str, ApiPath(pattern=r"^[A-Za-z0-9][A-Za-z0-9_-]{0,63}$")]
GroupId = Annotated[str, ApiPath(pattern=r"^grp_[0-9a-f]{32}$")]


def fail(code, message, status=409):
    raise HTTPException(
        status, detail={"error": {"code": code, "message": message, "details": None}}
    )


def lock(request, pid):
    if not hasattr(request.app.state, "course_locks"):
        request.app.state.course_locks = {}
    locks = request.app.state.course_locks
    return locks.setdefault(pid, asyncio.Lock())


def digest(value):
    return hashlib.sha256(
        json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode()
    ).hexdigest()


def load_project(request, pid):
    try:
        return request.app.state.store.load_project(pid)
    except ProjectNotFound:
        fail("PROJECT_NOT_FOUND", "执行项目不存在", 404)


def ensure_project(request, pid, name, kind="project", revision=1):
    store = request.app.state.store
    try:
        project = store.load_project(pid)
    except ProjectNotFound:
        project = Project(
            id=pid, name=name, metadata={"course_kind": kind, "course_revision": revision}
        )
        # A killed create may leave only empty managed directories. Never delete
        # files to repair it: finish the same fixed project metadata publication.
        root = store.project_dir(pid)
        if root.exists():
            for child in ("source", "cache", "transcript", "output", "logs"):
                (root / child).mkdir(exist_ok=True)
            store.save_project(project)
        else:
            store.create_project(project)
        return project
    if project.metadata.get("course_kind") != kind:
        fail("MIRROR_CONFLICT", "执行镜像类型冲突")
    return project


class MirrorProject(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str = Field(min_length=1, max_length=200)
    revision: int = Field(ge=1, strict=True)


class MirrorGroup(AudioGroupValues):
    revision: int = Field(ge=1, strict=True)


@router.put("/projects/{pid}")
async def mirror_project(pid: SafeId, body: MirrorProject, request: Request):
    async with lock(request, pid):
        project = ensure_project(request, pid, body.name, revision=body.revision)
        prior = project.metadata["course_revision"]
        if body.revision < prior or body.revision == prior and body.name != project.name:
            fail("MIRROR_CONFLICT", "项目镜像修订冲突")
        if body.revision > prior:
            project.name = body.name
            project.metadata["course_revision"] = body.revision
            request.app.state.store.save_project(project)
        return project


async def upload_digest(file, max_bytes):
    result = hashlib.sha256()
    total = 0
    while chunk := await file.read(1024 * 1024):
        total += len(chunk)
        if total > max_bytes:
            fail("FILE_TOO_LARGE", "文件过大", 413)
        result.update(chunk)
    await file.seek(0)
    return result.hexdigest(), total


def file_digest(path):
    result = hashlib.sha256()
    with path.open("rb") as source:
        while chunk := source.read(1024 * 1024):
            result.update(chunk)
    return result.hexdigest()


@router.put("/projects/{pid}/audios/{aid}")
async def mirror_audio(
    pid: SafeId,
    aid: SafeId,
    request: Request,
    file: UploadFile = File(...),
    source_language: str = Form(..., min_length=1, max_length=32),
    sha256: str = Form(..., pattern=r"^[0-9a-f]{64}$"),
    name: str | None = Form(None, max_length=200),
):
    if aid == "aud_primary":
        fail("AUDIO_ID_INVALID", "保留音频标识不可用", 422)
    source_language = _language_form("source_language", source_language)
    store = request.app.state.store
    maximum = request.app.state.settings.max_upload_mb * 1024 * 1024
    actual, total = await upload_digest(file, maximum)
    if actual != sha256:
        fail("CONTENT_DIGEST_MISMATCH", "音频摘要不匹配", 422)
    filename = file.filename or "audio.wav"
    if (
        Path(filename).name != filename
        or "/" in filename
        or "\\" in filename
        or any(ord(c) < 32 for c in filename)
    ):
        fail("INVALID_FILENAME", "文件名无效", 422)
    suffix = Path(filename).suffix.lower().lstrip(".")
    if suffix not in request.app.state.settings.allowed_extensions:
        fail("UNSUPPORTED_MEDIA_TYPE", "不支持的音频格式", 415)
    audio = AudioAsset(
        id=aid,
        name=name,
        source=SourceAsset(
            path=f"audios/{aid}/source/original.{suffix}",
            original_name=filename,
            media_type=file.content_type,
            size_bytes=total,
            language=source_language,
        ),
    )
    async with lock(request, pid):
        project = load_project(request, pid)
        intents = store._project_subdir(pid, "course-audio-intents")
        intent = intents / f"{aid}.json"
        if intent.is_symlink() or intent.is_junction():
            fail("MIRROR_CONFLICT", "音频意图路径无效")
        declaration = {"audio": audio.model_dump(mode="json"), "sha256": actual}
        if intent.exists():
            if json.loads(intent.read_text(encoding="utf-8")) != declaration:
                fail("MIRROR_CONFLICT", "音频镜像内容冲突")
        else:
            atomic_write_json(intent, declaration)
        existing = next((a for a in project.audios if a.id == aid), None)
        if existing:
            if (
                existing != audio
                or file_digest(store.scope(pid, aid).source_path(pid, existing.source.path))
                != actual
            ):
                fail("MIRROR_CONFLICT", "音频镜像内容冲突")
            return {"audio": existing, "sha256": actual}
        target = store.project_dir(pid) / "audios" / aid
        if target.exists():
            # append_audio publishes the complete directory before membership.
            # Recover only exactly matching bytes and the expected stable job.
            source = target / "source" / f"original.{suffix}"
            if (
                target.is_symlink()
                or target.is_junction()
                or source.is_symlink()
                or not source.is_file()
                or file_digest(source) != actual
            ):
                fail("MIRROR_CONFLICT", "未完成音频镜像内容冲突")
            Job.model_validate_json((target / "job.json").read_text(encoding="utf-8"))
            project.audios.append(audio)
            store.save_project(project)
        else:
            try:
                await store.append_audio(
                    pid, audio, Job(id=f"job_{aid}", project_id=pid, audio_id=aid), file, maximum
                )
            except SourceUploadTooLarge:
                fail("FILE_TOO_LARGE", "文件过大", 413)
        return {"audio": audio, "sha256": actual}


@router.put("/projects/{pid}/groups/{gid}")
async def mirror_group(pid: SafeId, gid: GroupId, body: MirrorGroup, request: Request):
    async with lock(request, pid):
        store = AudioGroupStore(request.app.state.store)
        load_project(request, pid)
        try:
            values = store._values(pid, body.model_dump(exclude={"revision"}))
        except ValueError:
            fail("GROUP_INVALID", "组内素材必须属于当前执行项目", 422)
        try:
            current = store.load(pid, gid)
        except FileNotFoundError:
            current = None
        if current:
            same = current.model_dump(include=set(values)) == values
            if body.revision < current.revision or body.revision == current.revision and not same:
                fail("MIRROR_CONFLICT", "组镜像修订冲突")
            if body.revision == current.revision:
                return current
        group = AudioGroup(
            id=gid,
            revision=body.revision,
            **values,
            created_at=current.created_at if current else datetime.now(timezone.utc),
        )
        path = store.path(pid, gid)
        path.parent.mkdir(exist_ok=True)
        store._write(path, group)
        return group


@router.post("/templates/{tid}/validate")
async def validate_template(tid: SafeId, body: WorkflowValidateRequest):
    issues = validate_workflow_graph(body.nodes, body.edges, body.schema_version)
    return {"valid": not issues, "errors": [i.model_dump(mode="json") for i in issues]}


@router.put("/templates/{tid}/workflow")
async def save_template(tid: SafeId, body: WorkflowSaveRequest, request: Request):
    async with lock(request, tid):
        ensure_project(request, tid, tid, kind="template")
        store = request.app.state.store
        current = store.load_workflow(tid)
        if current.revision != body.expected_revision:
            # Resolve a lost save response only against the immediately
            # following revision and identical normalized graph content.
            replay = bool(current.revision == body.expected_revision + 1)
            if not replay:
                fail("WORKFLOW_REVISION_CONFLICT", "工作流修订冲突")
        else:
            replay = False
        try:
            nodes = prepare_workflow_credentials(
                store,
                tid,
                body.nodes,
                body.credential_updates,
                body.request_id,
                body.expected_revision,
                existing_node_ids={n.id for n in current.nodes},
                replay=replay,
            )
            nodes, edges = normalize_workflow_graph(nodes, body.edges)
            if validate_workflow_graph(nodes, edges):
                fail("INVALID_WORKFLOW", "工作流无效", 422)
            if replay:
                if current.nodes != nodes or current.edges != edges:
                    fail("WORKFLOW_REVISION_CONFLICT", "工作流修订冲突")
                return current
            return store.save_workflow(
                tid, current, expected_revision=current.revision, nodes=nodes, edges=edges
            )
        except ConnectionSnapshotError as exc:
            fail(exc.code, str(exc), 422)
        except ValueError:
            fail("INVALID_WORKFLOW", "工作流无效", 422)


class FrozenGraph(WorkflowValidateRequest):
    model_config = ConfigDict(extra="forbid")


class ExecuteRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    template_id: str = Field(pattern=r"^[A-Za-z0-9][A-Za-z0-9_-]{0,63}$")
    graph: FrozenGraph
    bindings: dict[str, dict[str, object]] = Field(default_factory=dict, max_length=64)
    expected_group_revisions: dict[
        Annotated[str, Field(pattern=r"^grp_[0-9a-f]{32}$")],
        Annotated[int, Field(ge=1, strict=True)],
    ] = Field(default_factory=dict, max_length=64)
    target: Annotated[SourceTarget | CanvasTarget, Field(discriminator="kind")] = Field(
        default_factory=lambda: CanvasTarget(kind="canvas")
    )
    context_audio_id: str | None = None


def resource_keys(node):
    presentation = NODE_DEFINITIONS[node.type].presentation or {}
    keys = set()
    for name in ("resource_input", "result_input", "memory_input"):
        binding = presentation.get(name, {})
        keys.update(v for k, v in binding.items() if k.endswith("_key") and isinstance(v, str))
    return keys


def materialize_nodes(request, pid, eid, body):
    nodes = [node.model_copy(deep=True) for node in body.graph.nodes]
    by_id = {node.id: node for node in nodes}
    # Published templates carry configuration, never an implicit grant to use
    # their old project resources. Every execution declares resource bindings.
    for node in nodes:
        keys = resource_keys(node)
        if keys and node.id not in body.bindings:
            fail("RESOURCE_BINDING_REQUIRED", "执行必须明确绑定模板资源", 422)
        for key in keys:
            node.config.pop(key, None)
    for node_id, values in body.bindings.items():
        node = by_id.get(node_id)
        if node is None or not set(values) <= resource_keys(node):
            fail("RESOURCE_BINDING_INVALID", "只允许目录声明的资源绑定", 422)
        node.config.update(values)
    store = request.app.state.store
    for node in nodes:
        presentation = NODE_DEFINITIONS[node.type].presentation or {}
        binding = presentation.get("inline_connection_input")
        if binding:
            key = binding["credential_ref_key"]
            ref = node.config.get(key)
            if ref:
                secret = credential_operation(
                    store, "read", body.template_id, node.id, binding["provider_type"], ref
                )
                node.config[key] = credential_operation(
                    store,
                    "create",
                    pid,
                    node.id,
                    binding["provider_type"],
                    secret,
                    request_id=f"course:{eid}:{ref}",
                )
    return nodes


def intent_path(request, pid, eid):
    root = request.app.state.store._project_subdir(pid, "course-executions")
    path = root / f"{eid}.json"
    if path.is_symlink() or path.is_junction():
        fail("MIRROR_CONFLICT", "执行意图路径无效")
    return path


def find_batch(request, pid, eid):
    store = request.app.state.batches.store
    root = store.root(pid)
    if not root.exists():
        return None
    # BatchStore.list deliberately skips damaged files for ordinary browsing.
    # Submission must fail closed instead: silently skipping a committed record
    # could turn an unknown submission into a duplicate paid execution.
    try:
        for path in root.glob("bat_*.json"):
            batch = store.load(pid, path.stem)
            if batch.request_id == f"course:{eid}":
                return batch
    except (ValueError, OSError):
        fail("EXECUTION_RECONCILIATION_FAILED", "执行记录无法对账，请先恢复存储", 503)
    return None


def execution_response(request, pid, eid, batch):
    live = request.app.state.batches.get(pid, batch.id)
    return {"execution_id": eid, "project_id": pid, "batch_id": batch.id, "batch": live.detail()}


@router.post("/projects/{pid}/executions/{eid}", status_code=202)
async def execute(pid: SafeId, eid: SafeId, body: ExecuteRequest, request: Request):
    async with lock(request, pid):
        load_project(request, pid)
        # Reject obsolete embedded secrets and malformed graph configuration
        # before journaling any submitted graph.
        if validate_workflow_graph(body.graph.nodes, body.graph.edges):
            fail("INVALID_WORKFLOW", "工作流无效", 422)
        by_id = {node.id: node for node in body.graph.nodes}
        for node_id, values in body.bindings.items():
            if node_id not in by_id or not set(values) <= resource_keys(by_id[node_id]):
                fail("RESOURCE_BINDING_INVALID", "只允许目录声明的资源绑定", 422)
        path = intent_path(request, pid, eid)
        fingerprint = digest(body.model_dump(mode="json"))
        if path.exists():
            intent = json.loads(path.read_text(encoding="utf-8"))
            if intent["digest"] != fingerprint:
                fail("EXECUTION_REQUEST_CONFLICT", "执行标识已用于其他快照")
        else:
            atomic_write_json(
                path, {"digest": fingerprint, "request": body.model_dump(mode="json")}
            )
        existing = find_batch(request, pid, eid)
        if existing:
            return execution_response(request, pid, eid, existing)
        try:
            template = load_project(request, body.template_id)
            if template.metadata.get("course_kind") != "template":
                fail("TEMPLATE_INVALID", "模板凭据作用域无效", 422)
            nodes = materialize_nodes(request, pid, eid, body)
            from ..domain.workflow_scope import workflow_group_references

            groups = AudioGroupStore(request.app.state.store)
            referenced = {gid for _, gid in workflow_group_references(nodes)}
            if not referenced <= set(body.expected_group_revisions):
                fail("GROUP_REVISION_REQUIRED", "执行必须冻结所有引用组修订", 422)
            for gid, revision in body.expected_group_revisions.items():
                if (
                    not re.fullmatch(r"grp_[0-9a-f]{32}", gid)
                    or type(revision) is not int
                    or revision < 1
                ):
                    fail("GROUP_REVISION_INVALID", "组修订无效", 422)
                if groups.load(pid, gid).revision != revision:
                    fail("GROUP_REVISION_CONFLICT", "组修订与冻结快照不一致")
            store = request.app.state.store
            current = store.load_workflow(pid)
            document = store.save_workflow(
                pid,
                current,
                expected_revision=current.revision,
                nodes=nodes,
                edges=body.graph.edges,
            )
            batch = await request.app.state.batches.create(
                pid,
                document.workflow_revision,
                None,
                f"course:{eid}",
                target=body.target.model_dump(),
                context_audio_id=body.context_audio_id,
                expected_group_revisions=body.expected_group_revisions,
            )
            return execution_response(request, pid, eid, batch)
        except (ConnectionSnapshotError, ValueError, RuntimeError, FileNotFoundError) as exc:
            raise _creation_error(exc) from None


@router.get("/projects/{pid}/executions/{eid}")
async def get_execution(pid: SafeId, eid: SafeId, request: Request):
    load_project(request, pid)
    batch = find_batch(request, pid, eid)
    if batch is None:
        fail("EXECUTION_NOT_FOUND", "执行尚未提交", 404)
    return execution_response(request, pid, eid, batch)


@router.post("/projects/{pid}/executions/{eid}/cancel")
async def cancel_execution(pid: SafeId, eid: SafeId, request: Request):
    load_project(request, pid)
    batch = find_batch(request, pid, eid)
    if batch is None:
        fail("EXECUTION_NOT_FOUND", "执行尚未提交", 404)
    await request.app.state.batches.cancel(pid, batch.id)
    return execution_response(request, pid, eid, batch)


@router.get("/capabilities")
async def course_capabilities():
    return await capabilities()


@router.get("/templates/{tid}/workflow")
async def get_template(tid: SafeId, request: Request):
    project = load_project(request, tid)
    if project.metadata.get("course_kind") != "template":
        fail("TEMPLATE_NOT_FOUND", "模板不存在", 404)
    return request.app.state.store.load_workflow(tid)


@router.post("/resource-bindings")
async def describe_bindings(body: FrozenGraph):
    issues = validate_workflow_graph(body.nodes, body.edges)
    if issues:
        fail("INVALID_WORKFLOW", "工作流无效", 422)
    descriptors = []
    for node in body.nodes:
        presentation = NODE_DEFINITIONS[node.type].presentation or {}
        for kind in ("resource_input", "result_input", "memory_input"):
            declaration = presentation.get(kind)
            if declaration:
                descriptors.append(
                    {
                        "node_id": node.id,
                        "kind": kind,
                        "declaration": declaration,
                        "keys": sorted(resource_keys(node)),
                    }
                )
    return {"bindings": descriptors}
