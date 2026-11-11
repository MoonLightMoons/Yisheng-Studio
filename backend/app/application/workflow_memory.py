"""Freeze successful memory lineage; never consult latest runs."""

import asyncio

from ..domain.agent_translation import AgentMemory, packet_digest
from ..domain.node_execution import NodeExecutionError
from ..domain.workflow import WorkflowNodeStatus, WorkflowRunStatus


async def predecessor_memories(store, run, source_node_id, source_sequence):
    from ..domain.node_registry import NODE_DEFINITIONS
    from ..domain.workflow_scope import plan_source_scope
    from .workflow_checkpoints import load_checkpoint

    if run.status != WorkflowRunStatus.COMPLETED:
        raise NodeExecutionError("AGENT_MEMORY_PREDECESSOR_INVALID", "连续组前项没有成功完成")
    scope = plan_source_scope(run.workflow, run.source_node_id)
    if scope.source_node_id != source_node_id:
        raise NodeExecutionError("AGENT_MEMORY_SCOPE_MISMATCH", "连续记忆不属于当前来源分支")
    memory_nodes = [
        node
        for node in run.workflow.nodes
        if node.id in scope.node_ids and NODE_DEFINITIONS[node.type].memory_output_port
    ]
    if not memory_nodes:
        return {}
    if not run.batch_id or run.batch_source_sequence != source_sequence:
        raise NodeExecutionError("AGENT_MEMORY_PREDECESSOR_INVALID", "前驱记忆批次序号不一致")
    from .workflow_groups import source_group_id

    group_id = source_group_id(run.workflow, source_node_id)
    group = run.workflow.group_snapshots.get(group_id, {})
    if (
        group.get("mode") != "continuous"
        or source_sequence > len(group.get("audio_ids", []))
        or group["audio_ids"][source_sequence - 1] != run.audio_id
    ):
        raise NodeExecutionError("AGENT_MEMORY_SCOPE_MISMATCH", "连续记忆的分组顺序不一致")
    values = {}
    for node in memory_nodes:
        port = NODE_DEFINITIONS[node.type].memory_output_port
        if not port or node.id not in scope.node_ids:
            continue
        record = next((r for r in run.nodes if r.node_id == node.id), None)
        if record is None or record.status != WorkflowNodeStatus.COMPLETED or not record.checkpoint:
            raise NodeExecutionError("AGENT_MEMORY_PREDECESSOR_INVALID", "连续组前项缺少成功记忆")
        output = await load_checkpoint(store, run, node, record.checkpoint, asyncio.Event())
        memory = AgentMemory.model_validate(output.outputs[port].value).model_dump(mode="json")
        values[node.id] = {
            "run_id": run.id,
            "audio_id": run.audio_id,
            "batch_id": run.batch_id,
            "source_node_id": source_node_id,
            "source_sequence": source_sequence,
            "node_id": node.id,
            "port": port,
            "checkpoint_sha256": record.checkpoint["sha256"],
            "memory": memory,
            "group_id": group_id,
            "group_revision": group["revision"],
            "group_digest": packet_digest(group),
            "digest": memory["digest"],
        }
        publication_port = NODE_DEFINITIONS[node.type].publication_output_port
        if publication_port and publication_port in output.outputs:
            draft = output.outputs[publication_port].value
            if draft is not None:
                publication = run.knowledge_publications.get(node.id)
                if not publication:
                    raise NodeExecutionError(
                        "KNOWLEDGE_PREDECESSOR_INVALID", "前驱知识尚未成功发布"
                    )
                values[node.id]["knowledge_draft"] = draft
                values[node.id]["knowledge_publication"] = publication
    return values


async def validate_memory_predecessors(store, project_id, values):
    for node_id, evidence in values.items():
        try:
            run = store.load_workflow_run(project_id, evidence["audio_id"], evidence["run_id"])
            actual = await predecessor_memories(
                store, run, evidence["source_node_id"], evidence["source_sequence"]
            )
            if actual.get(node_id) != evidence:
                raise ValueError
        except (OSError, ValueError, KeyError, StopIteration, NodeExecutionError):
            raise NodeExecutionError(
                "AGENT_MEMORY_PREDECESSOR_INVALID", "前驱记忆缺失或证据已失效"
            ) from None


def validate_memory_scope(snapshot, source_node_id, audio_id, values):
    from .workflow_groups import source_group_id

    if not values:
        return
    group_id = source_group_id(snapshot, source_node_id)
    group = snapshot.group_snapshots.get(group_id, {})
    audios = group.get("audio_ids", [])
    if group.get("mode") != "continuous" or audio_id not in audios:
        raise NodeExecutionError("AGENT_MEMORY_SCOPE_MISMATCH", "当前来源不接受历史连续记忆")
    sequence = audios.index(audio_id) + 1
    for node_id, evidence in values.items():
        if (
            evidence.get("node_id") != node_id
            or evidence.get("source_node_id") != source_node_id
            or evidence.get("source_sequence") != sequence - 1
            or evidence.get("group_id") != group_id
            or evidence.get("group_digest") != packet_digest(group)
        ):
            raise NodeExecutionError(
                "AGENT_MEMORY_SCOPE_MISMATCH", "分组、顺序或背景已变化，请新建普通运行"
            )


def memory_for_node(context):
    evidence = context.run.memory_predecessors.get(context.node.id)
    if evidence is None:
        return None
    from ..domain.workflow_scope import plan_source_scope

    source = plan_source_scope(context.run.workflow, context.run.source_node_id).source_node_id
    if evidence.get("source_node_id") != source or evidence.get("node_id") != context.node.id:
        raise NodeExecutionError("AGENT_MEMORY_SCOPE_MISMATCH", "记忆来源与当前分支不一致")
    return AgentMemory.model_validate(evidence["memory"]).model_dump(mode="json")


def knowledge_for_node(context):
    """Use a frozen baseline and the exact successful predecessor, never a head."""
    from ..domain.knowledge import KnowledgeDraft, KnowledgeVersion, validate_order, visible_items
    from ..domain.workflow_scope import plan_source_scope
    from .workflow_groups import source_group_id

    if "group_knowledge" not in context.inputs:
        return None, None, None
    baseline = KnowledgeVersion.model_validate(context.input("group_knowledge").value)
    source_id = plan_source_scope(context.run.workflow, context.run.source_node_id).source_node_id
    group_id = source_group_id(context.run.workflow, source_id)
    group = context.run.workflow.group_snapshots.get(group_id, {})
    order = group.get("audio_ids", [])
    if baseline.group_id != group_id or context.run.audio_id not in order:
        raise NodeExecutionError("KNOWLEDGE_SCOPE_MISMATCH", "知识版本与当前输入组不一致")
    try:
        validate_order(baseline.group_audio_ids, order)
    except ValueError as error:
        raise NodeExecutionError("KNOWLEDGE_SCOPE_MISMATCH", str(error)) from None
    sequence = order.index(context.run.audio_id) + 1
    items = [i.model_dump(mode="json") for i in baseline.items]
    parent = baseline.id
    evidence = context.run.memory_predecessors.get(context.node.id, {})
    previous = evidence.get("knowledge_draft")
    if previous is not None:
        previous = KnowledgeDraft.model_validate(previous)
        if (previous.branch_id, previous.baseline_version_id) != (baseline.branch_id, baseline.id):
            raise NodeExecutionError("KNOWLEDGE_BASELINE_MISMATCH", "前驱知识与本次冻结基线分歧")
        if previous.group_id != group_id or previous.group_audio_ids != order:
            raise NodeExecutionError("KNOWLEDGE_SCOPE_MISMATCH", "前驱知识顺序与当前组不一致")
        items = [i.model_dump(mode="json") for i in previous.items]
        parent = evidence["knowledge_publication"]["version_id"]
    draft = {
        "group_id": group_id,
        "branch_id": baseline.branch_id,
        "parent_version_id": parent,
        "baseline_version_id": baseline.id,
        "group_audio_ids": order,
        "items": items,
    }
    return draft, visible_items(items, sequence), sequence


async def prepare_knowledge_publications(store, run, cancel_event):
    """Write invisible immutable files; caller commits references with run completion."""
    from ..domain.knowledge import KnowledgeDraft, new_version
    from ..domain.node_execution import NodeExecutionCancelled
    from ..domain.node_registry import NODE_DEFINITIONS
    from ..storage.knowledge_store import KnowledgeStore
    from .workflow_checkpoints import load_checkpoint

    publications = {}
    knowledge = KnowledgeStore(store)
    for node in run.workflow.nodes:
        port = NODE_DEFINITIONS[node.type].publication_output_port
        record = next((r for r in run.nodes if r.node_id == node.id), None)
        if (
            not port
            or record is None
            or record.status != WorkflowNodeStatus.COMPLETED
            or record.execution_kind == "reused"
        ):
            continue
        if not record.checkpoint:
            raise NodeExecutionError("KNOWLEDGE_CHECKPOINT_REQUIRED", "知识草稿缺少成功结果快照")
        if cancel_event.is_set() or run.cancel_requested:
            raise NodeExecutionCancelled()
        output = await load_checkpoint(store, run, node, record.checkpoint, cancel_event)
        raw = output.outputs[port].value
        if raw is None:
            continue
        draft = KnowledgeDraft.model_validate(raw)
        knowledge.load(
            run.project_id,
            draft.group_id,
            draft.branch_id,
            draft.parent_version_id,
            check_order=False,
        )
        version = new_version(
            **draft.model_dump(mode="json"),
            origin="agent",
            created_at=record.finished_at.isoformat().replace("+00:00", "Z"),
            source_run_id=run.id,
            source_audio_id=run.audio_id,
            source_node_id=node.id,
            source_checkpoint_sha256=record.checkpoint["sha256"],
        )
        knowledge.write_version(run.project_id, version)
        publications[node.id] = {
            "version_id": version.id,
            "branch_id": version.branch_id,
            "group_id": version.group_id,
            "digest": version.digest,
            "checkpoint_sha256": version.source_checkpoint_sha256,
        }
    if cancel_event.is_set() or run.cancel_requested:
        raise NodeExecutionCancelled()
    return publications
