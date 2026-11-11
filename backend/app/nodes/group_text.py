"""Explicit historical group results, evaluated only from frozen text."""

from pydantic import BaseModel, ConfigDict, Field, model_validator

from ..domain.group_corpus import GroupCorpus, corpus_text
from ..domain.node_categories import INPUT
from ..domain.node_contracts import CapabilityField, NodeDefinition
from ..domain.node_execution import NodeExecutionError, NodeResult


class ResultSelection(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    audio_id: str = Field(min_length=1, max_length=128)
    run_id: str = Field(pattern=r"^wfr_[0-9a-f]{32}$")
    node_id: str = Field(min_length=1, max_length=64)
    port: str = Field(min_length=1, max_length=64)
    text_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")


class GroupTextConfig(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    group_id: str = Field(default="", pattern=r"^(?:|grp_[0-9a-f]{32})$")
    selections: list[ResultSelection] = Field(default_factory=list, max_length=1000)

    @model_validator(mode="after")
    def unique(self):
        if len({s.audio_id for s in self.selections}) != len(self.selections):
            raise ValueError("组文本选择不能重复")
        if self.selections and not self.group_id:
            raise ValueError("请先选择音频组")
        return self


def normalize(config):
    return GroupTextConfig.model_validate(config).model_dump(mode="json")


async def freeze(store, project_id, node, snapshot, *, draft=False):
    from ..application.workflow_resources import freeze_group_text

    return await freeze_group_text(store, project_id, node, snapshot, draft=draft)


async def execute(context):
    raw = context.run.workflow.resource_snapshots.get(context.node.id)
    if raw is None:
        raise NodeExecutionError("GROUP_TEXT_SNAPSHOT_REQUIRED", "运行缺少冻结的组文本")
    try:
        packet = GroupCorpus.model_validate(raw).model_dump(mode="json")
    except ValueError:
        raise NodeExecutionError("GROUP_TEXT_RESULT_INVALID", "冻结组文本无效") from None
    result = NodeResult()
    result.add("group_corpus", packet)
    result.add("string", corpus_text(packet))
    return result


def definition():
    return NodeDefinition(
        type="group_text",
        label="组文本读取",
        category=INPUT,
        input_ports=(),
        output_ports=("group_corpus", "string"),
        terminal=False,
        config_kind="group_selector",
        required_input_ports=(),
        fields=(
            CapabilityField(key="group_id", type="string", default=""),
            CapabilityField(key="selections", type="json", default=[]),
        ),
        normalize_config=normalize,
        validate_config=normalize,
        execute=execute,
        evaluate_config=execute,
        evaluation_kind="configuration",
        can_start_without_inputs=True,
        freeze_resources=freeze,
        presentation={
            "result_input": {
                "kind": "group_text",
                "group_key": "group_id",
                "selection_key": "selections",
            }
        },
    )
