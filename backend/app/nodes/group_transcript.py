"""Read this run's explicitly frozen transcript without recognizing audio."""

from uuid import uuid4

from ..domain.group_corpus import GroupCorpus
from ..domain.node_categories import INPUT
from ..domain.node_config import normalize_empty_config
from ..domain.node_contracts import NodeDefinition
from ..domain.node_execution import NodeExecutionError, NodeResult


def validate_corpus_scope(context, corpus):
    from ..application.workflow_groups import source_group_id
    from ..domain.workflow_scope import plan_source_scope

    scope = plan_source_scope(context.run.workflow, context.run.source_node_id)
    group_id = source_group_id(context.run.workflow, scope.source_node_id)
    if group_id and corpus.group_id != group_id:
        raise NodeExecutionError("GROUP_TEXT_SCOPE_MISMATCH", "组文本与当前输入分组不一致")
    member = next((m for m in corpus.members if m.audio_id == context.run.audio_id), None)
    if member is None:
        raise NodeExecutionError("GROUP_TEXT_SCOPE_MISMATCH", "组文本不包含当前音频")
    return member


async def execute(context):
    from ..application.workflow_asr import TranscriptData, _write_bytes
    from ..domain.workflow import WorkflowArtifact

    normalize_empty_config(context.node.config)
    corpus = GroupCorpus.model_validate(context.input("group_corpus").value)
    member = validate_corpus_scope(context, corpus)
    transcript = member.transcript.model_copy(deep=True)
    if transcript.project_id != context.run.project_id:
        raise NodeExecutionError("GROUP_TEXT_SCOPE_MISMATCH", "历史转写不属于当前项目")
    target = context.store.workflow_artifact_path(
        context.run.project_id,
        context.run.audio_id,
        context.run.id,
        context.node.id,
        "transcript.json",
    )
    size, digest = await _write_bytes(
        target, transcript.model_dump_json().encode("utf-8"), context.cancel_event
    )
    artifact = WorkflowArtifact(
        artifact_id=f"art_{uuid4().hex}",
        port="transcript",
        filename="transcript.json",
        media_type="application/json",
        size_bytes=size,
        sha256=digest,
        download_url=f"/api/v1/projects/{context.run.project_id}/audios/{context.run.audio_id}/workflow-runs/{context.run.id}/outputs/{context.node.id}/download",
    )
    result = NodeResult(artifact=artifact)
    result.add("transcript", TranscriptData(path=target, transcript=transcript))
    return result


def definition():
    return NodeDefinition(
        type="group_transcript",
        label="组内文本",
        category=INPUT,
        input_ports=("audio", "group_corpus"),
        output_ports=("transcript",),
        terminal=False,
        config_kind="none",
        required_input_ports=("audio", "group_corpus"),
        normalize_config=normalize_empty_config,
        validate_config=normalize_empty_config,
        execute=execute,
    )
