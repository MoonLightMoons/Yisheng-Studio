"""Read one explicitly selected immutable knowledge version."""

from pydantic import BaseModel, ConfigDict, Field

from ..domain.knowledge import KnowledgeVersion, validate_order
from ..domain.node_categories import INPUT
from ..domain.node_contracts import CapabilityField, NodeDefinition
from ..domain.node_execution import NodeExecutionError, NodeResult


class KnowledgeConfig(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    group_id: str = Field(default="", pattern=r"^(?:|grp_[0-9a-f]{32})$")
    branch_id: str = Field(default="", pattern=r"^(?:|kbr_[0-9a-f]{32})$")
    version_id: str = Field(default="", pattern=r"^(?:|kbv_[0-9a-f]{64})$")


def normalize(config):
    return KnowledgeConfig.model_validate(config).model_dump(mode="json")


async def freeze(store, project_id, node, snapshot, *, draft=False):
    from ..storage.knowledge_store import KnowledgeStore

    config = normalize(node.config)
    if not all(config.values()):
        if draft:
            return None
        raise NodeExecutionError("KNOWLEDGE_VERSION_REQUIRED", "请选择知识组、分支和具体版本")
    try:
        version = KnowledgeStore(store).load(
            project_id, config["group_id"], config["branch_id"], config["version_id"]
        )
        group = snapshot.group_snapshots.get(version.group_id)
        if group:
            validate_order(version.group_audio_ids, group["audio_ids"])
        return version.model_dump(mode="json")
    except (OSError, ValueError):
        raise NodeExecutionError(
            "KNOWLEDGE_SCOPE_MISMATCH", "知识版本无效或组顺序已改变，请重新选择版本或新建分支"
        ) from None


async def execute(context):
    raw = context.run.workflow.resource_snapshots.get(context.node.id)
    if raw is None:
        raise NodeExecutionError("KNOWLEDGE_SNAPSHOT_REQUIRED", "运行缺少冻结的知识版本")
    result = NodeResult()
    result.add("group_knowledge", KnowledgeVersion.model_validate(raw).model_dump(mode="json"))
    return result


def definition():
    return NodeDefinition(
        type="group_knowledge",
        label="组知识库",
        category=INPUT,
        input_ports=(),
        output_ports=("group_knowledge",),
        terminal=False,
        config_kind="knowledge_selector",
        required_input_ports=(),
        fields=tuple(
            CapabilityField(key=key, type="string", default="")
            for key in ("group_id", "branch_id", "version_id")
        ),
        normalize_config=normalize,
        validate_config=normalize,
        execute=execute,
        evaluate_config=execute,
        evaluation_kind="configuration",
        can_start_without_inputs=True,
        freeze_resources=freeze,
        presentation={
            "memory_input": {
                "group_key": "group_id",
                "branch_key": "branch_id",
                "version_key": "version_id",
            }
        },
    )
