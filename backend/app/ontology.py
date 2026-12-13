"""Single source of truth for the TechAtlas graph ontology.

Every workflow that asks a model for entities or relations must import its
type vocabulary and prompt fragments from here. Keeping labels, definitions,
direction rules and type constraints in one place prevents each prompt from
drifting into its own incompatible relation semantics.

The ontology separates two kinds of edges:

* technical relations (``TechnicalRelationType``) describe facts or inferences
  between technical objects;
* ``IN_DOMAIN`` is a structural membership edge to the domain root and never
  claims a technical relationship.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

EntityType = Literal[
    "CONCEPT",
    "TECHNIQUE",
    "TOOL",
    "APPLICATION",
    "BENCHMARK",
    "CUSTOM_ENTITY",
]

# Bridge nodes are created without custom label/definition fields, so they
# may only use one of the five closed core types.
BridgeEntityType = Literal[
    "CONCEPT",
    "TECHNIQUE",
    "TOOL",
    "APPLICATION",
    "BENCHMARK",
]

TechnicalRelationType = Literal[
    "DEPENDS_ON",
    "OPTIMIZES",
    "COMBINES_WITH",
    "EVOLVES_FROM",
    "APPLIES_TO",
    "EVALUATED_ON",
    "IS_A",
    "PART_OF",
    "USES",
]

ExtractionRelationType = Literal[
    "DEPENDS_ON",
    "OPTIMIZES",
    "COMBINES_WITH",
    "EVOLVES_FROM",
    "APPLIES_TO",
    "EVALUATED_ON",
    "IS_A",
    "PART_OF",
    "USES",
    "CUSTOM_RELATION",
]

BridgeRelationType = Literal[
    "DEPENDS_ON",
    "OPTIMIZES",
    "COMBINES_WITH",
    "EVOLVES_FROM",
    "APPLIES_TO",
    "EVALUATED_ON",
    "IS_A",
    "PART_OF",
    "USES",
    "IN_DOMAIN",
]

TECHNICAL_RELATION_TYPES: tuple[str, ...] = (
    "DEPENDS_ON",
    "OPTIMIZES",
    "COMBINES_WITH",
    "EVOLVES_FROM",
    "APPLIES_TO",
    "EVALUATED_ON",
    "IS_A",
    "PART_OF",
    "USES",
)
EXTRACTION_RELATION_TYPES: tuple[str, ...] = (
    *TECHNICAL_RELATION_TYPES,
    "CUSTOM_RELATION",
)
BRIDGE_RELATION_TYPES: tuple[str, ...] = (
    *TECHNICAL_RELATION_TYPES,
    "IN_DOMAIN",
)


@dataclass(frozen=True)
class RelationSpec:
    code: str
    label: str
    definition: str
    example: str
    # ``None`` means the endpoint type is unconstrained. A set constrains the
    # endpoint unless the endpoint is CUSTOM_ENTITY (whose semantics are open).
    source_types: frozenset[str] | None = None
    target_types: frozenset[str] | None = None


RELATION_SPECS: dict[str, RelationSpec] = {
    "DEPENDS_ON": RelationSpec(
        code="DEPENDS_ON",
        label="依赖",
        definition=(
            "起点在逻辑或实现上依赖终点；方向为 依赖方 → 被依赖方。"
        ),
        example="zk-Rollup → 零知识证明",
    ),
    "OPTIMIZES": RelationSpec(
        code="OPTIMIZES",
        label="优化",
        definition=(
            "起点改进终点的性能、效率或体验；方向为 优化者 → 被优化者。"
        ),
        example="FlashAttention-3 → 注意力机制",
    ),
    "COMBINES_WITH": RelationSpec(
        code="COMBINES_WITH",
        label="融合",
        definition=(
            "两者结合形成新方案；方向不表示从属，按对称关系理解。"
        ),
        example="知识图谱 → 大语言模型",
    ),
    "EVOLVES_FROM": RelationSpec(
        code="EVOLVES_FROM",
        label="演进自",
        definition=(
            "起点由终点演进、替代或升级而来；方向为 新 → 旧。"
        ),
        example="GRPO → PPO",
    ),
    "APPLIES_TO": RelationSpec(
        code="APPLIES_TO",
        label="应用于",
        definition=(
            "起点技术、方法或工具被用于终点所描述的场景或领域；"
            "方向为 技术 → 场景，终点不能是另一个工具、平台或评测基准。"
        ),
        example="零知识证明 → 隐私交易",
        target_types=frozenset(
            {"CONCEPT", "APPLICATION", "CUSTOM_ENTITY"}
        ),
    ),
    "EVALUATED_ON": RelationSpec(
        code="EVALUATED_ON",
        label="评测于",
        definition=(
            "起点在终点这个评测基准或数据集上被评测；"
            "方向为 被评测对象 → 评测基准。"
        ),
        example="GRPO → MATH-500",
        target_types=frozenset({"BENCHMARK", "CUSTOM_ENTITY"}),
    ),
    "IS_A": RelationSpec(
        code="IS_A",
        label="是一种",
        definition=(
            "分类关系：起点是终点的一种类型、子类或具体实例；"
            "方向为 具体 → 抽象。"
        ),
        example="蚂蚁链 → 区块链",
    ),
    "PART_OF": RelationSpec(
        code="PART_OF",
        label="包含于",
        definition=(
            "组成关系：起点是终点的一部分或成员；"
            "方向为 部分 → 整体。"
        ),
        example="共识层 → 区块链架构",
    ),
    "USES": RelationSpec(
        code="USES",
        label="采用",
        definition=(
            "起点在实现或运行中采用、基于或建立在终点技术之上；"
            "方向为 使用者 → 被使用者。"
        ),
        example="蚂蚁链 → 拜占庭容错共识",
        target_types=frozenset(
            {"CONCEPT", "TECHNIQUE", "TOOL", "BENCHMARK", "CUSTOM_ENTITY"}
        ),
    ),
    "IN_DOMAIN": RelationSpec(
        code="IN_DOMAIN",
        label="所属领域",
        definition=(
            "领域归属（结构关系）：起点属于终点所代表的领域。"
            "仅用于指向领域根节点，只表示图谱结构归属，不表示技术断言。"
        ),
        example="蚂蚁链 → 区块链（领域根节点）",
        target_types=frozenset({"CONCEPT", "CUSTOM_ENTITY"}),
    ),
    "CUSTOM_RELATION": RelationSpec(
        code="CUSTOM_RELATION",
        label="自定义关系",
        definition=(
            "以上关系类型都无法准确表达时使用；必须提供 "
            "custom_label 与 custom_definition。"
        ),
        example="平台 → 项目（发布）",
    ),
}

RELATION_LABELS: dict[str, str] = {
    code: spec.label for code, spec in RELATION_SPECS.items()
}


def relation_catalog(
    relation_types: tuple[str, ...],
    *,
    include_custom_relation: bool = False,
) -> str:
    """Render the relation vocabulary for a system prompt."""

    codes = list(relation_types)
    if (
        include_custom_relation
        and "CUSTOM_RELATION" not in codes
    ):
        codes.append("CUSTOM_RELATION")
    lines: list[str] = []
    for code in codes:
        spec = RELATION_SPECS[code]
        lines.append(
            f"- {code}（{spec.label}）：{spec.definition} "
            f"示例：{spec.example}"
        )
    return "\n".join(lines)


def relation_selection_rules(
    *,
    include_in_domain: bool,
    include_custom_relation: bool,
) -> str:
    """Direction and selection rules shared by all extraction prompts."""

    rules = [
        "1. 方向必须按语义确定：`A → B` 读作“A 是 B 的该关系”，"
        "禁止为了把节点连上图而反转方向或勉强选择类型。",
        "2. 分类归属优先使用 IS_A：起点是终点的一种类型、子类或具体"
        "实例时使用，方向为 具体 → 抽象。例如“蚂蚁链 IS_A 区块链”，"
        "不得写成“蚂蚁链 APPLIES_TO 区块链”。",
        "3. 组成关系使用 PART_OF：起点是终点的一部分或成员时使用，"
        "方向为 部分 → 整体。",
        "4. 技术采用使用 USES：起点采用、基于或建立在终点技术之上时"
        "使用，方向为 使用者 → 被使用者。",
        "5. APPLIES_TO 只表示“技术、方法或工具被用于某个场景或领域”，"
        "方向为 技术 → 场景；终点不能是另一个工具、平台或评测基准。",
        "6. EVALUATED_ON 的终点必须是评测基准或数据集；EVOLVES_FROM "
        "的方向是 新 → 旧；OPTIMIZES 的方向是 优化者 → 被优化者。",
    ]
    if include_in_domain:
        rules.append(
            "7. 领域根节点只是图谱锚点，不是普通技术实体。推断出的、"
            "指向领域根节点的关系必须使用 IN_DOMAIN，不得用 APPLIES_TO、"
            "DEPENDS_ON 等技术关系表达领域归属。"
        )
    else:
        rules.append(
            "7. 领域根节点只是图谱锚点，不是技术实体；不要把领域归属"
            "包装成技术关系，关系必须来自输入中明确陈述的事实。"
        )
    if include_custom_relation:
        rules.append(
            "8. 以上类型都无法准确表达时，才使用 CUSTOM_RELATION，并"
            "提供 custom_label 与 custom_definition。"
        )
    else:
        rules.append(
            "8. 以上类型都无法准确表达时，不要强行连接；保持孤岛，"
            "输出 can_bridge=false。"
        )
    return "\n".join(rules)


def validate_relation_types(
    relation_type: str,
    source_type: str,
    target_type: str,
    *,
    target_is_root: bool = False,
) -> str | None:
    """Return a deterministic rejection code, or None when valid.

    This is the cheap invariant layer that runs before persistence. It does
    not attempt to judge semantic truth; it rejects combinations that are
    structurally impossible under the ontology (for example EVALUATED_ON to a
    non-benchmark, or IN_DOMAIN to a non-root node).
    """

    spec = RELATION_SPECS.get(relation_type)
    if spec is None:
        return "UNKNOWN_RELATION_TYPE"
    if relation_type == "CUSTOM_RELATION":
        return None
    if relation_type == "IN_DOMAIN":
        if not target_is_root:
            return "IN_DOMAIN_TARGET_NOT_ROOT"
        if (
            spec.target_types
            and target_type not in spec.target_types
            and target_type != "CUSTOM_ENTITY"
        ):
            return "RELATION_TARGET_TYPE_MISMATCH"
        return None
    if (
        spec.source_types
        and source_type not in spec.source_types
        and source_type != "CUSTOM_ENTITY"
    ):
        return "RELATION_SOURCE_TYPE_MISMATCH"
    if (
        spec.target_types
        and target_type not in spec.target_types
        and target_type != "CUSTOM_ENTITY"
    ):
        return "RELATION_TARGET_TYPE_MISMATCH"
    return None
