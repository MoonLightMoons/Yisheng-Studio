"""Validate explicit historical references and freeze their actual text."""

import asyncio
import json

from ..domain.agent_translation import packet_digest
from ..domain.current_text import read_current_text
from ..domain.group_corpus import build_corpus
from ..domain.node_execution import NodeExecutionError
from ..domain.workflow import WorkflowNodeStatus, WorkflowRunStatus


async def read_result(store, project_id, audio_id, run_id, node_id, port):
    from ..domain.workflow_scope import plan_source_scope
    from .workflow_checkpoints import load_checkpoint

    run = store.load_workflow_run(project_id, audio_id, run_id)
    if (
        run.project_id != project_id
        or run.audio_id != audio_id
        or run.status
        in {
            WorkflowRunStatus.PENDING,
            WorkflowRunStatus.RUNNING,
            WorkflowRunStatus.CANCELLING,
        }
    ):
        raise ValueError("历史运行尚未结束")
    scope = plan_source_scope(run.workflow, run.source_node_id)
    node = next((n for n in run.workflow.nodes if n.id == node_id and n.id in scope.node_ids), None)
    record = next((r for r in run.nodes if r.node_id == node_id), None)
    if (
        node is None
        or record is None
        or record.status != WorkflowNodeStatus.COMPLETED
        or not record.checkpoint
    ):
        raise ValueError("节点没有成功发布的检查点")
    result = await load_checkpoint(store, run, node, record.checkpoint, asyncio.Event())
    data = result.outputs[port]
    from ..domain.node_registry import resolve_port, type_is_compatible

    actual_type = data.type_id or resolve_port(port, node).type_id
    if not type_is_compatible(actual_type, "transcript"):
        raise ValueError("结果不是转写文本")
    segments, language = read_current_text(data.value.transcript)
    if not segments:
        raise ValueError("结果文本为空")
    return (
        run,
        node,
        record,
        segments,
        language,
        packet_digest({"language": language, "segments": segments}),
        data.value.transcript,
    )


async def freeze_group_text(store, project_id, node, snapshot, *, draft=False):
    from ..nodes.group_text import GroupTextConfig
    from ..storage.audio_group_store import AudioGroupStore

    config = GroupTextConfig.model_validate(node.config)
    if draft and not config.selections:
        return None
    if not config.group_id:
        raise NodeExecutionError("GROUP_TEXT_GROUP_REQUIRED", "请选择组文本的音频组")
    group = AudioGroupStore(store).load(project_id, config.group_id)
    from ..domain.workflow_scope import plan_source_scope, source_nodes
    from .workflow_groups import source_group_id

    for source in source_nodes(snapshot.nodes):
        scope = plan_source_scope(snapshot, source.id)
        selected_group = source_group_id(snapshot, source.id)
        if node.id in scope.node_ids and selected_group and selected_group != group.id:
            raise NodeExecutionError("GROUP_TEXT_SCOPE_MISMATCH", "组文本与输入来源分组不一致")
    previous = snapshot.resource_snapshots.get(node.id)
    if not draft and previous and previous.get("group_revision") != group.revision:
        raise NodeExecutionError("GROUP_REVISION_CONFLICT", "组资料已变化，请重新保存组文本选择")
    if [s.audio_id for s in config.selections] != group.audio_ids or not group.audio_ids:
        raise NodeExecutionError(
            "GROUP_TEXT_MEMBER_MISSING", "请按组内顺序为每份音频明确选择历史结果"
        )
    members = []
    for index, selected in enumerate(config.selections, 1):
        try:
            run, _, _, segments, language, text_digest, transcript = await read_result(
                store,
                project_id,
                selected.audio_id,
                selected.run_id,
                selected.node_id,
                selected.port,
            )
        except (OSError, ValueError, KeyError, StopIteration, NodeExecutionError):
            raise NodeExecutionError(
                "GROUP_TEXT_RESULT_INVALID", "所选历史文本缺失、损坏或不可复用"
            ) from None
        if text_digest != selected.text_sha256:
            raise NodeExecutionError(
                "GROUP_TEXT_RESULT_CHANGED", "所选历史文本摘要不匹配，请重新选择"
            )
        from ..domain.workflow_scope import plan_source_scope

        members.append(
            {
                "audio_id": selected.audio_id,
                "sequence": index,
                "run_id": run.id,
                "source_node_id": plan_source_scope(
                    run.workflow, run.source_node_id
                ).source_node_id,
                "node_id": selected.node_id,
                "port": selected.port,
                "language": language,
                "segments": segments,
                "transcript": transcript.model_dump(mode="json"),
            }
        )
    try:
        return build_corpus(
            {
                "version": "1",
                "group_id": group.id,
                "group_revision": group.revision,
                "mode": group.mode,
                "members": members,
            }
        )
    except ValueError:
        raise NodeExecutionError("GROUP_TEXT_TOO_LARGE", "组文本超出支持大小或结构无效") from None


async def freeze_node_resources(store, snapshot, project_id, node_ids=None, *, draft=False):
    from ..domain.node_registry import NODE_DEFINITIONS
    from .workflow_connections import ConnectionSnapshotError

    frozen = snapshot.model_copy(deep=True)
    if draft:
        frozen.resource_snapshots = {}
    for node in frozen.nodes:
        if node_ids is not None and node.id not in node_ids:
            continue
        hook = NODE_DEFINITIONS[node.type].freeze_resources
        if hook is None:
            continue
        try:
            packet = await hook(store, project_id, node, frozen, draft=draft)
        except NodeExecutionError as error:
            raise ConnectionSnapshotError(error.code, str(error)) from None
        except (OSError, ValueError):
            raise ConnectionSnapshotError(
                "GROUP_TEXT_RESULT_INVALID", "组文本引用无效或已删除"
            ) from None
        if packet is not None:
            frozen.resource_snapshots[node.id] = packet
    return frozen


async def result_candidates(
    store, project_id, group, *, limit=100, offset=0, member_limit=20, member_offset=0
):
    from ..domain.node_registry import resolve_port, type_is_compatible
    from ..domain.workflow_scope import plan_source_scope

    project = store.load_project(project_id)
    names = {a.id: (a.name or a.source.original_name) for a in project.audios}
    members = []
    candidate_count = 0
    candidate_bytes = 0
    for member_index, audio_id in enumerate(
        group.audio_ids[member_offset : member_offset + member_limit], member_offset
    ):
        runs, total = store.list_workflow_runs(project_id, audio_id, limit=limit, offset=offset)
        candidates = []
        for summary in runs:
            await asyncio.sleep(0)
            try:
                run = store.load_workflow_run(project_id, audio_id, summary.id)
                for node in run.workflow.nodes:
                    from ..domain.node_registry import NODE_DEFINITIONS

                    for port in NODE_DEFINITIONS[node.type].output_ports:
                        if not type_is_compatible(resolve_port(port, node).type_id, "transcript"):
                            continue
                        try:
                            _, _, record, _, language, digest, _ = await read_result(
                                store, project_id, audio_id, run.id, node.id, port
                            )
                        except (OSError, ValueError, KeyError, StopIteration, NodeExecutionError):
                            continue
                        candidate = {
                            "run_id": run.id,
                            "source_node_id": plan_source_scope(
                                run.workflow, run.source_node_id
                            ).source_node_id,
                            "node_id": node.id,
                            "node_type": node.type,
                            "node_label": NODE_DEFINITIONS[node.type].label,
                            "port": port,
                            "completed_at": record.finished_at,
                            "language": language,
                            "text_sha256": digest,
                        }
                        candidate_count += 1
                        candidate_bytes += len(
                            json.dumps(candidate, default=str, ensure_ascii=False).encode()
                        )
                        if candidate_count > 2000 or candidate_bytes > 1024 * 1024:
                            raise NodeExecutionError(
                                "RESULT_CANDIDATES_TOO_LARGE",
                                "候选页过大，请减小成员数或历史页大小",
                            )
                        candidates.append(candidate)
            except (OSError, ValueError, KeyError):
                continue
        members.append(
            {
                "audio_id": audio_id,
                "display_name": names.get(audio_id, audio_id),
                "member_index": member_index,
                "candidates": candidates,
                "reason": None if candidates else "NO_COMPLETED_TRANSCRIPT",
                "total_runs": total,
                "has_more_runs": offset + len(runs) < total,
            }
        )
    return {
        "group_id": group.id,
        "group_revision": group.revision,
        "members": members,
        "audio_ids": group.audio_ids,
        "limit": limit,
        "offset": offset,
        "total_members": len(group.audio_ids),
        "member_limit": member_limit,
        "member_offset": member_offset,
        "has_more_members": member_offset + member_limit < len(group.audio_ids),
    }
