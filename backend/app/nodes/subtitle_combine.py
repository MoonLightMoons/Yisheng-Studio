"""Combine the explicit current text of two aligned transcript inputs."""

from uuid import uuid4

from pydantic import BaseModel, ConfigDict, Field

from ..domain.node_categories import OUTPUT
from ..domain.node_contracts import NodeDefinition, fields_from_model
from ..domain.node_execution import NodeResult
from ..domain.subtitle_composition import (
    SubtitleComposition,
    SubtitleCompositionData,
    SubtitleCompositionDocument,
    SubtitleOrder,
    project_composition,
)


class SubtitleCombineConfig(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    order: SubtitleOrder = Field(default="first_second", description="字幕顺序")


def normalize(config):
    return SubtitleCombineConfig.model_validate(config).model_dump(mode="json")


async def execute(context):
    from ..application.workflow_asr import _write_bytes
    from ..domain.workflow import WorkflowArtifact

    config = SubtitleCombineConfig.model_validate(context.node.config)
    composition = SubtitleComposition(
        order=config.order,
        first=context.input("first_text").value.transcript.model_copy(deep=True),
        second=context.input("second_text").value.transcript.model_copy(deep=True),
    )
    transcript = project_composition(composition)
    document = SubtitleCompositionDocument(composition=composition, transcript=transcript)
    payload = document.validated_bytes(project_id=context.run.project_id)
    target = context.store.workflow_artifact_path(
        context.run.project_id,
        context.run.audio_id,
        context.run.id,
        context.node.id,
        "subtitle_composition.json",
    )
    size, digest = await _write_bytes(target, payload, context.cancel_event)
    artifact = WorkflowArtifact(
        artifact_id=f"art_{uuid4().hex}",
        port="subtitle_composition",
        filename="subtitle_composition.json",
        media_type="application/json",
        size_bytes=size,
        sha256=digest,
        download_url=(
            f"/api/v1/projects/{context.run.project_id}/audios/{context.run.audio_id}"
            f"/workflow-runs/{context.run.id}/outputs/{context.node.id}/download"
        ),
    )
    result = NodeResult(artifact=artifact)
    result.add("subtitle_composition", SubtitleCompositionData(target, transcript, composition))
    return result


def definition():
    return NodeDefinition(
        type="subtitle_combine",
        label="字幕组合",
        category=OUTPUT,
        input_ports=("first_text", "second_text"),
        required_input_ports=("first_text", "second_text"),
        output_ports=("subtitle_composition",),
        terminal=False,
        config_kind="object",
        fields=fields_from_model(
            SubtitleCombineConfig,
            widgets={
                "order": (
                    "select",
                    [
                        {"value": "first_second", "label": "第一路在上"},
                        {"value": "second_first", "label": "第二路在上"},
                    ],
                )
            },
        ),
        normalize_config=normalize,
        validate_config=normalize,
        execute=execute,
    )
