"""Agent translation composing the same transcript and model contracts."""

import json
from dataclasses import replace
from uuid import uuid4

from ..domain.agent_translation import AgentOptions, new_memory
from ..domain.context_values import TranslationOptions, optional_packet
from ..domain.node_categories import PARAMETERS
from ..domain.node_contracts import fields_from_model
from ..domain.node_execution import NodeExecutionError, NodeResult
from . import llm_translate


async def execute(context):
    from ..adapters.agent_translation import translate
    from ..application.workflow_asr import TranscriptData, _write_bytes
    from ..application.workflow_groups import source_group_id
    from ..application.workflow_memory import memory_for_node
    from ..domain.configuration import resolve_model
    from ..domain.current_text import read_current_text, with_current_text
    from ..domain.group_corpus import GroupCorpus
    from ..domain.workflow import WorkflowArtifact
    from ..domain.workflow_scope import plan_source_scope

    llm_translate.validate_inputs(context)
    options = optional_packet(context, "translation_options", TranslationOptions)
    agent_options = optional_packet(context, "agent_options", AgentOptions)
    preferences = (
        context.input("context").value
        if "context" in context.inputs
        else llm_translate.normalize(context.node.config)["context"]
    )
    upstream = context.input("transcript").value.transcript
    items, language = read_current_text(upstream)
    if not items:
        raise NodeExecutionError("LLM_TRANSLATION_INPUT_EMPTY", "输入转写没有可翻译片段")
    corpus = None
    if "group_corpus" in context.inputs:
        corpus = GroupCorpus.model_validate(context.input("group_corpus").value).model_dump(
            mode="json"
        )
        scope = plan_source_scope(context.run.workflow, context.run.source_node_id)
        selected_group = source_group_id(context.run.workflow, scope.source_node_id)
        if selected_group and corpus["group_id"] != selected_group:
            raise NodeExecutionError("GROUP_TEXT_SCOPE_MISMATCH", "组文本与当前输入分组不一致")
        if context.run.audio_id not in {m["audio_id"] for m in corpus["members"]}:
            raise NodeExecutionError("GROUP_TEXT_SCOPE_MISMATCH", "组文本不包含当前音频")
    memory = memory_for_node(context)
    connection, model, parameters, api_key = await resolve_model(
        context, context.input("llm_model").value, "translation", options.timeout_seconds
    )
    translated = await translate(
        items=items,
        source_language=language or None,
        context=preferences,
        connection=connection,
        api_key=api_key,
        model=model,
        batch_size=options.batch_size,
        max_batch_characters=options.max_batch_characters,
        context_segments=options.context_segments,
        max_attempts=options.max_attempts,
        additional_parameters=parameters,
        cancel_event=context.cancel_event,
        agent_options=agent_options,
        group_corpus=corpus,
        memory=memory,
        source_id=context.run.audio_id,
    )
    mapping = translated.translations
    if set(mapping) != {i["id"] for i in items} or any(
        not isinstance(t, str) or not t.strip() for t in mapping.values()
    ):
        raise NodeExecutionError("LLM_TRANSLATION_OUTPUT_INVALID", "Agent翻译片段不完整")
    # Every remembered assertion must quote frozen evidence; no model-only facts.
    sources = {context.run.audio_id: {i["id"]: i["text"] for i in items}}
    if corpus:
        sources.update(
            {m["audio_id"]: {s["id"]: s["text"] for s in m["segments"]} for m in corpus["members"]}
        )
    sources[context.run.audio_id] = {i["id"]: i["text"] for i in items}
    inherited = {
        json.dumps(i, sort_keys=True, ensure_ascii=False) for i in (memory or {}).get("items", [])
    }
    candidates = []
    for item in translated.memory_candidates:
        if json.dumps(item, sort_keys=True, ensure_ascii=False) not in inherited:
            if any(
                e["source_id"] not in sources
                or e["segment_id"] not in sources[e["source_id"]]
                or e["quote"] not in sources[e["source_id"]][e["segment_id"]]
                for e in item.get("evidence", [])
            ) or not item.get("evidence"):
                raise NodeExecutionError(
                    "AGENT_MEMORY_EVIDENCE_INVALID", "Agent记忆没有有效的文本依据"
                )
        candidates.append(item)
    if len(candidates) > agent_options.max_memory_items:
        raise NodeExecutionError("AGENT_MEMORY_LIMIT", "Agent记忆超出本次条目限制")
    packet = new_memory(candidates, memory["digest"] if memory else None)
    transcript = upstream.model_copy(deep=True)
    for segment in transcript.segments:
        segment.translated_text = mapping[segment.id]
    transcript = with_current_text(transcript, "translated_text", translated.language)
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
    report = {
        "stage": "completed",
        "request_count": translated.request_count,
        "review_rounds": translated.review_summary.get("review_rounds", 0),
        "issues_found": translated.review_summary.get("issues_found", 0),
        "memory_version": packet["id"],
        "memory_item_count": len(packet["items"]),
        "memory_items": packet["items"][:20],
        "tool_steps": translated.review_summary.get("tool_steps", 0),
        "retrieved_characters": translated.review_summary.get("retrieved_characters", 0),
        "usage": translated.usage,
        "source_refs": [
            {"audio_id": m["audio_id"], "run_id": m["run_id"], "node_id": m["node_id"]}
            for m in (corpus or {}).get("members", [])
        ],
    }
    artifact = WorkflowArtifact(
        artifact_id=f"art_{uuid4().hex}",
        port="transcript",
        filename="transcript.json",
        media_type="application/json",
        size_bytes=size,
        sha256=digest,
        download_url=f"/api/v1/projects/{context.run.project_id}/audios/{context.run.audio_id}/workflow-runs/{context.run.id}/outputs/{context.node.id}/download",
    )
    result = NodeResult(artifact=artifact, agent_report=report)
    result.add("transcript", TranscriptData(path=target, transcript=transcript))
    result.add("agent_memory", packet)
    result.add("report", json.dumps(report, ensure_ascii=False))
    return result


def definition():
    base = llm_translate.definition()
    return replace(
        base,
        type="agent_translate",
        label="Agent翻译",
        execute=execute,
        input_ports=(*base.input_ports, "agent_options", "group_corpus"),
        output_ports=("transcript", "agent_memory", "report"),
        execution_version="1",
        memory_output_port="agent_memory",
        presentation={"agent_report": True},
    )


def options_definition():
    from .configuration_values import _definition

    return replace(
        _definition(
            "agent_options",
            "Agent参数",
            AgentOptions,
            "agent_options",
            lambda config: AgentOptions.model_validate(config),
        ),
        category=PARAMETERS,
        fields=fields_from_model(AgentOptions),
    )
