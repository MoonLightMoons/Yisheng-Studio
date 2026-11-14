import shutil
from copy import deepcopy
from dataclasses import replace
from types import SimpleNamespace

import pytest
from app.application.workflow_asr import _render_text
from app.application.workflow_checkpoints import copy_checkpoint, create_checkpoint
from app.domain.current_text import read_current_text, with_current_text
from app.domain.node_execution import (
    NodeData,
    NodeExecutionCancelled,
    NodeExecutionContext,
    NodeExecutionError,
)
from app.domain.node_registry import NODE_DEFINITIONS, type_is_compatible
from app.domain.subtitle_composition import (
    SubtitleComposition,
    SubtitleCompositionData,
    SubtitleCompositionDocument,
    project_composition,
)
from app.domain.transcript import Segment, Transcript
from app.domain.workflow import WorkflowNode
from app.main import create_app
from app.nodes.checkpoint_codecs import SUBTITLE_COMPOSITION_CODEC, TRANSCRIPT_CODEC
from app.nodes.subtitle_combine import execute
from httpx import ASGITransport, AsyncClient

from test_audio_groups import create_group
from test_llm_translate_node import artifact_bytes, setup, start
from test_llm_translate_node import translator as translator
from test_workflow_checkpoints import checkpoint_setup as checkpoint_setup
from test_workflow_reuse import plan, rerun_body, submit


def sources():
    first = Transcript(
        project_id="project",
        stage="translated",
        language="ja",
        segments=[
            Segment(
                id="a",
                start=1,
                end=2,
                source_text="原文",
                normalized_text="规范",
                translated_text="English",
                metadata={"custom": "preserved"},
            ),
            Segment(id="b", start=3, end=4, source_text="原文二", translated_text="Other"),
        ],
    )
    first = with_current_text(first, "translated_text", "en")
    second = first.model_copy(deep=True)
    second.segments[0].translated_text = "Français"
    second.segments[1].translated_text = "Autre"
    second = with_current_text(second, "translated_text", "fr")
    second.segments.reverse()
    return first, second


def compose(order="first_second"):
    first, second = sources()
    composition = SubtitleComposition(first=first, second=second, order=order)
    transcript = project_composition(composition)
    return SubtitleCompositionDocument(composition=composition, transcript=transcript)


@pytest.mark.parametrize(
    "order,expected",
    [
        ("first_second", "English\nFrançais"),
        ("second_first", "Français\nEnglish"),
    ],
)
def test_current_text_is_lossless_ordered_and_not_field_guessing(order, expected):
    document = compose(order)
    items, language = read_current_text(document.transcript)
    assert items[0] == {"id": "a", "text": expected}
    assert language == "mul"
    for original, projected in zip(
        document.composition.first.segments, document.transcript.segments
    ):
        assert original.source_text == projected.source_text
        assert original.normalized_text == projected.normalized_text
        assert original.translated_text == projected.translated_text
    assert document.composition.second.segments[0].id == "b"
    assert document.transcript.segments[0].metadata["custom"] == "preserved"
    assert expected in _render_text(document.transcript, "srt")
    assert _render_text(document.transcript, "txt").startswith(expected + "\n")
    assert type_is_compatible("subtitle_composition", "transcript")
    assert not type_is_compatible("transcript", "subtitle_composition")
    assert document.validated_bytes()
    translated = document.transcript.model_copy(deep=True)
    for segment in translated.segments:
        segment.translated_text = "new translation"
    translated = with_current_text(translated, "translated_text", "de")
    assert read_current_text(translated)[0][0]["text"] == "new translation"
    assert read_current_text(translated)[1] == "de"


@pytest.mark.parametrize(
    "mutation,code",
    [
        (lambda first, second: setattr(second, "project_id", "other"), "SUBTITLE_SOURCE_MISMATCH"),
        (lambda first, second: second.segments.clear(), "SUBTITLE_INPUT_EMPTY"),
        (
            lambda first, second: setattr(second.segments[0], "id", second.segments[1].id),
            "SUBTITLE_SEGMENTS_MISMATCH",
        ),
        (
            lambda first, second: setattr(second.segments[0], "id", "different"),
            "SUBTITLE_SEGMENTS_MISMATCH",
        ),
        (
            lambda first, second: setattr(second.segments[0], "end", 5),
            "SUBTITLE_TIMESTAMPS_MISMATCH",
        ),
        (
            lambda first, second: (
                setattr(second.segments[0], "start", None),
                setattr(second.segments[0], "end", None),
            ),
            "SUBTITLE_TIMESTAMPS_MISMATCH",
        ),
    ],
)
def test_alignment_rejects_missing_ids_sources_and_times(mutation, code):
    first, second = sources()
    mutation(first, second)
    with pytest.raises(NodeExecutionError) as caught:
        project_composition(SubtitleComposition(first=first, second=second))
    assert caught.value.code == code


def test_missing_timestamps_allow_text_but_not_timed_formats():
    first, second = sources()
    for transcript in (first, second):
        for segment in transcript.segments:
            segment.start = segment.end = None
    result = project_composition(SubtitleComposition(first=first, second=second))
    assert "English\nFrançais" in _render_text(result, "txt")
    for format_name in ("srt", "vtt", "lrc"):
        with pytest.raises(ValueError):
            _render_text(result, format_name)


@pytest.mark.parametrize(
    "mutation,code",
    [
        (lambda t: t.metadata["current_text"].update(language="en"), "CURRENT_TEXT_INVALID"),
        (lambda t: t.metadata["current_text"].update(extra=True), "CURRENT_TEXT_INVALID"),
        (lambda t: t.segments[0].metadata.pop("current_text_lines"), "CURRENT_TEXT_MISSING"),
        (
            lambda t: (
                t.segments[0].metadata["current_text_lines"].append({"text": "x", "language": "en"})
            ),
            "CURRENT_TEXT_INVALID",
        ),
        (
            lambda t: t.segments[0].metadata["current_text_lines"][0].update(text=" "),
            "CURRENT_TEXT_MISSING",
        ),
        (
            lambda t: t.segments[0].metadata["current_text_lines"][0].update(text="x" * 100001),
            "SUBTITLE_TEXT_LIMIT_EXCEEDED",
        ),
    ],
)
def test_v2_view_validation(mutation, code):
    document = compose()
    mutation(document.transcript)
    with pytest.raises(NodeExecutionError) as caught:
        read_current_text(document.transcript)
    assert caught.value.code == code


def test_projection_rejects_tampering_and_json_limit(monkeypatch):
    document = compose()
    document.transcript.segments[0].source_text = "tampered"
    with pytest.raises(NodeExecutionError, match="输入快照"):
        document.validated_bytes()
    document = compose()
    monkeypatch.setattr("app.domain.subtitle_composition.MAX_SUBTITLE_JSON_BYTES", 20)
    with pytest.raises(NodeExecutionError) as caught:
        document.validated_bytes()
    assert caught.value.code == "SUBTITLE_TEXT_LIMIT_EXCEEDED"


def test_same_language_and_old_monolingual_bytes_are_unchanged():
    first, second = sources()
    second = with_current_text(second, "translated_text", "en")
    result = project_composition(SubtitleComposition(first=first, second=second))
    assert read_current_text(result)[1] == "en"
    assert _render_text(first, "txt").encode() == b"English\nOther\n"
    assert _render_text(first, "srt").encode() == (
        b"1\n00:00:01,000 --> 00:00:02,000\nEnglish\n\n2\n00:00:03,000 --> 00:00:04,000\nOther\n"
    )
    assert TRANSCRIPT_CODEC.id == "transcript" and TRANSCRIPT_CODEC.version == "1"
    assert SUBTITLE_COMPOSITION_CODEC.version == "1"


@pytest.mark.asyncio
async def test_real_checkpoint_copies_both_sources_and_survives_source_deletion(checkpoint_setup):
    store, new_run, cancel = checkpoint_setup
    source, target = new_run(), new_run()
    first, second = sources()
    first.project_id = second.project_id = source.project_id
    node = WorkflowNode(id="combine", type="subtitle_combine", config={})
    context = NodeExecutionContext(
        store,
        source,
        node,
        {
            "first_text": NodeData("first_text", SimpleNamespace(transcript=first)),
            "second_text": NodeData("second_text", SimpleNamespace(transcript=second)),
        },
        None,
        cancel,
    )
    result = await execute(context)
    descriptor = await create_checkpoint(store, source, node, result, "fingerprint", cancel)
    copied, restored = await copy_checkpoint(store, source, target, node, descriptor, cancel)
    value = restored.outputs["subtitle_composition"].value
    assert isinstance(value, SubtitleCompositionData)
    assert copied.output_digest == descriptor.output_digest
    assert value.path.stat().st_nlink == 1
    assert value.path.is_relative_to(
        store.workflow_run_dir(target.project_id, target.audio_id, target.id)
    )
    shutil.rmtree(store.workflow_run_dir(source.project_id, source.audio_id, source.id))
    assert value.document().validated_bytes() == value.path.read_bytes()
    assert _render_text(value.transcript, "txt") == "English\nFrançais\nOther\nAutre\n"
    assert value.composition.first.segments[0].source_text == "原文"


@pytest.mark.asyncio
async def test_cancelled_composition_publishes_nothing(checkpoint_setup):
    store, new_run, cancel = checkpoint_setup
    run = new_run()
    first, second = sources()
    first.project_id = second.project_id = run.project_id
    node = WorkflowNode(id="combine", type="subtitle_combine")
    cancel.set()
    context = NodeExecutionContext(
        store,
        run,
        node,
        {
            "first_text": NodeData("first_text", SimpleNamespace(transcript=first)),
            "second_text": NodeData("second_text", SimpleNamespace(transcript=second)),
        },
        None,
        cancel,
    )
    with pytest.raises(NodeExecutionCancelled):
        await execute(context)
    assert not list(
        store.workflow_run_dir(run.project_id, run.audio_id, run.id).rglob("*composition*")
    )
    assert not list(
        store.workflow_run_dir(run.project_id, run.audio_id, run.id).rglob("checkpoint.json")
    )


async def save_combination(client, pid, document, *, after_translation=False):
    body = {
        "expected_revision": document["revision"],
        "nodes": deepcopy(document["nodes"]),
        "edges": deepcopy(document["edges"]),
    }
    body["nodes"].append({"id": "combine", "type": "subtitle_combine", "config": {}})
    for edge in body["edges"]:
        if edge["target"] in ({"llm2"} if after_translation else {"preview", "output"}):
            if edge["target_port"] == "transcript":
                edge.update(source="combine", source_port="subtitle_composition")
    body["edges"].extend(
        [
            dict(
                id="first-combine",
                source="asr",
                source_port="transcript",
                target="combine",
                target_port="first_text",
            ),
            dict(
                id="second-combine",
                source="llm1",
                source_port="transcript",
                target="combine",
                target_port="second_text",
            ),
        ]
    )
    response = await client.put(f"/api/v1/projects/{pid}/workflow", json=body)
    assert response.status_code == 200, response.text
    return response.json()


@pytest.mark.asyncio
async def test_export_rerun_reuses_composition_and_input_swap_invalidates(tmp_path, translator):
    app = create_app(tmp_path)
    app.state.jobs.delay_ms = 0
    calls = []
    original = NODE_DEFINITIONS["asr"].execute

    async def counted(context):
        calls.append(1)
        return await original(context)

    from unittest.mock import patch

    with patch.dict(NODE_DEFINITIONS, asr=replace(NODE_DEFINITIONS["asr"], execute=counted)):
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            pid, aid, document = await setup(client)
            document = await save_combination(client, pid, document)
            source = await start(client, app, pid, aid, document)
            assert source.status.value == "completed", source.error
            assert b"original\nen|original" in artifact_bytes(app.state.store, source, "output")
            body = rerun_body(document, source)
            preview = await plan(client, pid, aid, body)
            assert preview["valid"], preview
            assert "combine" in preview["reuse_node_ids"]
            result = await submit(client, app, pid, aid, body)
            assert result.status.value == "completed", result.error
            assert len(calls) == len(translator["calls"]) == 1
            assert artifact_bytes(app.state.store, source, "output") == artifact_bytes(
                app.state.store, result, "output"
            )
            for edge in document["edges"]:
                if edge["target"] == "combine":
                    edge["target_port"] = (
                        "second_text" if edge["target_port"] == "first_text" else "first_text"
                    )
            response = await client.put(
                f"/api/v1/projects/{pid}/workflow",
                json={
                    "expected_revision": document["revision"],
                    "nodes": document["nodes"],
                    "edges": document["edges"],
                },
            )
            assert response.status_code == 200, response.text
            changed = await plan(
                client, pid, aid, rerun_body(response.json(), source, request="changed")
            )
            assert not changed["valid"]
            assert any(issue["code"] == "RERUN_UPSTREAM_CHANGED" for issue in changed["issues"])
            reordered = await submit(
                client,
                app,
                pid,
                aid,
                rerun_body(response.json(), source, node="combine", request="reordered"),
            )
            assert reordered.status.value == "completed", reordered.error
            assert b"en|original\noriginal" in artifact_bytes(app.state.store, reordered, "output")
            assert len(calls) == len(translator["calls"]) == 1


@pytest.mark.asyncio
async def test_translation_after_composition_reads_both_lines_and_corpus_freezes_them(
    tmp_path, translator
):
    app = create_app(tmp_path)
    app.state.jobs.delay_ms = 0
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        pid, aid, document = await setup(client, two=True)
        document = await save_combination(client, pid, document, after_translation=True)
        result = await start(client, app, pid, aid, document)
        assert result.status.value == "completed", result.error
        assert translator["calls"][1]["items"] == [
            {"id": "stable-id", "text": "original\nen|original"}
        ]
        group = await create_group(client, pid, audio_ids=[aid])
        response = await client.get(
            f"/api/v1/projects/{pid}/audio-groups/{group['id']}/result-candidates"
        )
        assert response.status_code == 200, response.text
        candidate = next(
            c for c in response.json()["members"][0]["candidates"] if c["node_id"] == "combine"
        )
        from app.application.workflow_resources import freeze_group_text

        node = WorkflowNode(
            id="group_text",
            type="group_text",
            config={
                "group_id": group["id"],
                "selections": [
                    {
                        "audio_id": aid,
                        **{k: candidate[k] for k in ("run_id", "node_id", "port", "text_sha256")},
                    }
                ],
            },
        )
        packet = await freeze_group_text(app.state.store, pid, node, result.workflow, draft=True)
        assert packet["members"][0]["segments"] == [
            {"id": "stable-id", "text": "original\nen|original"}
        ]
        assert packet["members"][0]["language"] == "mul"
        assert (
            read_current_text(Transcript.model_validate(packet["members"][0]["transcript"]))[0]
            == packet["members"][0]["segments"]
        )


@pytest.mark.asyncio
async def test_agent_reads_composition_and_export_reuse_does_not_publish_knowledge_again(
    tmp_path, translator, monkeypatch
):
    from app.adapters.agent_translation import AgentTranslationResult
    from app.domain.knowledge import propose_items
    from app.storage.knowledge_store import KnowledgeStore

    app = create_app(tmp_path)
    app.state.jobs.delay_ms = 0
    agent_calls, asr_calls = [], []
    original = NODE_DEFINITIONS["asr"].execute

    async def counted(context):
        asr_calls.append(1)
        return await original(context)

    async def agent(**kwargs):
        agent_calls.append(kwargs)
        item = kwargs["items"][0]
        proposal = {
            "kind": "term",
            "key": "example",
            "value": "fixed",
            "evidence": [
                {
                    "source_id": kwargs["source_id"],
                    "segment_id": item["id"],
                    "quote": item["text"],
                }
            ],
        }
        knowledge = propose_items(
            kwargs["knowledge_items"],
            [proposal],
            {kwargs["source_id"]: {i["id"]: i["text"] for i in kwargs["items"]}},
            kwargs["group_audio_ids"],
            kwargs["visibility_sequence"],
        )
        return AgentTranslationResult(
            {i["id"]: "Agent|" + i["text"] for i in kwargs["items"]},
            "de",
            1,
            {},
            [{k: i[k] for k in ("kind", "key", "value", "evidence")} for i in knowledge],
            {"review_rounds": 1},
            knowledge_items=knowledge,
        )

    monkeypatch.setattr("app.adapters.agent_translation.translate", agent)
    monkeypatch.setitem(NODE_DEFINITIONS, "asr", replace(NODE_DEFINITIONS["asr"], execute=counted))
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        pid, aid, document = await setup(client, two=True)
        document = await save_combination(client, pid, document, after_translation=True)
        group = await create_group(client, pid, audio_ids=[aid])
        created_response = await client.post(
            f"/api/v1/projects/{pid}/audio-groups/{group['id']}/knowledge/branches",
            json={"name": "test"},
        )
        assert created_response.status_code == 201, created_response.text
        created = created_response.json()
        next(n for n in document["nodes"] if n["id"] == "input")["config"] = {
            "group_id": group["id"]
        }
        next(n for n in document["nodes"] if n["id"] == "llm2")["type"] = "agent_translate"
        document["nodes"].append(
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
        document["edges"].append(
            dict(
                id="knowledge-agent",
                source="knowledge",
                source_port="group_knowledge",
                target="llm2",
                target_port="group_knowledge",
            )
        )
        response = await client.put(
            f"/api/v1/projects/{pid}/workflow",
            json={
                "expected_revision": document["revision"],
                "nodes": document["nodes"],
                "edges": document["edges"],
            },
        )
        assert response.status_code == 200, response.text
        document = response.json()
        source = await start(client, app, pid, aid, document)
        assert source.status.value == "completed", source.error
        assert agent_calls[0]["items"] == [{"id": "stable-id", "text": "original\nen|original"}]
        assert agent_calls[0]["source_language"] == "mul"
        assert "llm2" in source.knowledge_publications
        store = KnowledgeStore(app.state.store)
        count = len(store.versions(pid, group["id"], created["branch"]["id"]))
        rerun = await submit(client, app, pid, aid, rerun_body(document, source))
        assert rerun.status.value == "completed", rerun.error
        assert not rerun.knowledge_publications
        assert len(agent_calls) == len(asr_calls) == len(translator["calls"]) == 1
        assert len(store.versions(pid, group["id"], created["branch"]["id"])) == count


@pytest.mark.asyncio
async def test_mismatch_blocks_only_descendants_and_keeps_successful_upstream(
    tmp_path, translator, monkeypatch
):
    original = NODE_DEFINITIONS["llm_translate"].execute

    async def mismatched(context):
        result = await original(context)
        result.outputs["transcript"].value.transcript.segments[0].id = "different-id"
        return result

    monkeypatch.setitem(
        NODE_DEFINITIONS,
        "llm_translate",
        replace(NODE_DEFINITIONS["llm_translate"], execute=mismatched),
    )
    app = create_app(tmp_path)
    app.state.jobs.delay_ms = 0
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        pid, aid, document = await setup(client)
        document = await save_combination(client, pid, document)
        run = await start(client, app, pid, aid, document)
        records = {r.node_id: r for r in run.nodes}
        assert (
            records["asr"].status.value
            == records["llm1"].status.value
            == records["raw"].status.value
            == "completed"
        )
        assert records["combine"].status.value == "failed"
        assert records["combine"].error.type == "SUBTITLE_SEGMENTS_MISMATCH"
        assert records["output"].status.value == "blocked"
        assert records["output"].artifact is None
        assert records["combine"].checkpoint is None


def test_cross_source_merge_remains_rejected():
    from app.domain.workflow import WorkflowEdge, validate_workflow_graph

    nodes = [
        WorkflowNode(id="s1", type="audio_input"),
        WorkflowNode(id="s2", type="audio_input"),
        WorkflowNode(id="asr1", type="asr"),
        WorkflowNode(id="asr2", type="asr"),
        WorkflowNode(id="combine", type="subtitle_combine"),
        WorkflowNode(id="out", type="text_output"),
    ]
    edges = [
        WorkflowEdge(
            id=str(i),
            source=source,
            source_port=source_port,
            target=target,
            target_port=target_port,
        )
        for i, (source, source_port, target, target_port) in enumerate(
            [
                ("s1", "audio", "asr1", "audio"),
                ("s2", "audio", "asr2", "audio"),
                ("asr1", "transcript", "combine", "first_text"),
                ("asr2", "transcript", "combine", "second_text"),
                ("combine", "subtitle_composition", "out", "transcript"),
            ]
        )
    ]
    assert any(
        issue.code == "SOURCE_SCOPE_MERGE" and issue.node_id == "combine"
        for issue in validate_workflow_graph(nodes, edges)
    )


@pytest.mark.parametrize(
    "limit_name,limit", [("MAX_CURRENT_TEXT_CHARACTERS", 10), ("MAX_CURRENT_TEXT_SEGMENTS", 1)]
)
def test_v2_total_text_and_segment_limits_do_not_apply_to_v1(monkeypatch, limit_name, limit):
    document = compose()
    monkeypatch.setattr("app.domain.current_text." + limit_name, limit)
    with pytest.raises(NodeExecutionError) as caught:
        read_current_text(document.transcript)
    assert caught.value.code == "SUBTITLE_TEXT_LIMIT_EXCEEDED"
    assert read_current_text(document.composition.first)[0][0]["text"] == "English"


@pytest.mark.asyncio
async def test_specialized_codec_rejects_forged_view_and_unsafe_metadata(tmp_path):
    from app.domain.checkpoint import CheckpointUnavailable

    document = compose()
    path = tmp_path / "composition.json"
    context = SimpleNamespace(run=SimpleNamespace(project_id="project"), file=lambda key: path)
    document.transcript.segments[0].metadata["current_text_lines"][0]["text"] = "forged"
    path.write_text(document.model_dump_json(), encoding="utf-8")
    with pytest.raises(NodeExecutionError) as caught:
        await SUBTITLE_COMPOSITION_CODEC.decode({"file": "file_0.json"}, context)
    assert caught.value.code == "CURRENT_TEXT_INVALID"
    document = compose()
    document.composition.second.metadata["api_key"] = "not-permitted"
    path.write_bytes(document.validated_bytes())
    with pytest.raises(CheckpointUnavailable):
        await SUBTITLE_COMPOSITION_CODEC.decode({"file": "file_0.json"}, context)


@pytest.mark.parametrize(
    "order,expected",
    [
        (
            "first_second",
            "[00:01.00]English\n[00:01.00]Français\n[00:03.00]Other\n[00:03.00]Autre\n",
        ),
        (
            "second_first",
            "[00:01.00]Français\n[00:01.00]English\n[00:03.00]Autre\n[00:03.00]Other\n",
        ),
    ],
)
def test_v2_lrc_stamps_each_display_line_in_order(order, expected):
    assert _render_text(compose(order).transcript, "lrc").encode() == expected.encode()


@pytest.mark.parametrize(
    "order,first_lines",
    [
        ("first_second", ["English", "continued", "", "last", "Français", "suite"]),
        ("second_first", ["Français", "suite", "English", "continued", "", "last"]),
    ],
)
def test_v2_lrc_stamps_internal_newlines_and_preserves_empty_lines(order, first_lines):
    first, second = sources()
    first.segments[0].translated_text = "English\r\ncontinued\r\n\r\nlast"
    second.segments[1].translated_text = "Français\rsuite"
    transcript = project_composition(SubtitleComposition(first=first, second=second, order=order))
    first_block = "".join("[00:01.00]" + line + "\n" for line in first_lines)
    second_lines = ["Other", "Autre"] if order == "first_second" else ["Autre", "Other"]
    expected = first_block + "".join("[00:03.00]" + line + "\n" for line in second_lines)
    assert _render_text(transcript, "lrc").encode() == expected.encode()


def test_v1_lrc_internal_newline_bytes_are_unchanged():
    first, _ = sources()
    first.segments[0].translated_text = "English\r\ncontinued\r\n\r\nlast"
    assert _render_text(first, "lrc").encode() == (
        b"[00:01.00]English\ncontinued\n\nlast\n[00:03.00]Other\n"
    )


@pytest.mark.parametrize(
    "config",
    [{"order": "first_second"}, {"order": "second_first"}, {"unknown": True}, None, [], False],
)
def test_combine_accepts_only_empty_config_and_publishes_no_fields(config):
    definition = NODE_DEFINITIONS["subtitle_combine"]
    assert definition.fields == ()
    assert definition.config_kind == "none"
    assert definition.execution_version == "2"
    assert definition.normalize_config({}) == {}
    with pytest.raises(ValueError):
        definition.normalize_config(config)


@pytest.mark.asyncio
async def test_legacy_second_first_document_still_decodes_without_rewriting(tmp_path):
    document = compose("second_first")
    path = tmp_path / "legacy-subtitle-composition.json"
    original = document.validated_bytes()
    path.write_bytes(original)
    context = SimpleNamespace(run=SimpleNamespace(project_id="project"), file=lambda key: path)
    value = await SUBTITLE_COMPOSITION_CODEC.decode({"file": "file_0.json"}, context)
    assert value.composition.order == "second_first"
    assert value.document() == document
    assert _render_text(value.transcript, "txt") == "Français\nEnglish\nAutre\nOther\n"
    assert value.document().validated_bytes() == path.read_bytes() == original
