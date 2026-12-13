"""Execution unit catalog for observability and UI labels.

Only Atlas is an Agent: it owns the tool-calling loop and decides which
capability to invoke next. Every other unit is a deterministic workflow,
sub-flow, model task or model service, and each unit has exactly one
user-facing name (``display_name``). ``key`` is an internal identifier, not
an alias.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

UnitType = Literal[
    "AGENT",
    "WORKFLOW",
    "MODEL_TASK",
    "MODEL_SERVICE",
]


@dataclass(frozen=True)
class ExecutionUnitProfile:
    key: str
    display_name: str
    unit_type: UnitType
    group_label: str
    work_unit: str
    role: str
    triggers: tuple[str, ...]
    model_policy: str
    outputs: tuple[str, ...]
    visibility: tuple[str, ...]
    boundaries: tuple[str, ...]
    metrics_available: bool = True


EXECUTION_UNITS: tuple[ExecutionUnitProfile, ...] = (
    ExecutionUnitProfile(
        key="atlas",
        display_name="Atlas",
        unit_type="AGENT",
        group_label="前台 Agent",
        work_unit="对话轮次",
        role="Atlas：意图路由、只读查询、PROPOSE 与候选草稿",
        triggers=("AGENT",),
        model_policy="会话模型",
        outputs=(
            "atlas_sessions",
            "atlas_messages",
            "atlas_actions",
            "candidate_domain_pool（候选草稿）",
        ),
        visibility=(
            "领域地图/近期动态/待办有界投影",
            "图谱与领域只读工具",
            "候选状态",
            "最近一期简报摘要",
        ),
        boundaries=(
            "不能确认/晋升/忽略候选",
            "不能创建正式领域",
            "不能操作信源、系统设置或密钥",
        ),
    ),
    ExecutionUnitProfile(
        key="domain_scout",
        display_name="领域侦察",
        unit_type="WORKFLOW",
        group_label="后台工作流",
        work_unit="文章",
        role="逐篇发现外部技术 × 当前领域的候选领域",
        triggers=("EVENT", "WRITE_AUTO"),
        model_policy="后台抽取模型/会话选择",
        outputs=("candidate_domain_pool raw candidate",),
        visibility=("命中领域的原文与章程", "现有领域与候选键"),
        boundaries=(
            "不抽取知识实体/关系",
            "不生成完整章程或信源方案",
            "不创建或晋升领域",
        ),
    ),
    ExecutionUnitProfile(
        key="knowledge_extraction",
        display_name="知识抽取",
        unit_type="WORKFLOW",
        group_label="后台工作流",
        work_unit="处理行",
        role="混合本体抽取实体/关系并产出候选知识",
        triggers=("EVENT", "WRITE_AUTO"),
        model_policy="extraction.background_model",
        outputs=(
            "PENDING_ADMISSION entities",
            "PENDING_ADMISSION relations",
            "evidence_links",
        ),
        visibility=("原文片段", "领域章程与关键词"),
        boundaries=(
            "不发现候选领域",
            "不直接写 VERIFIED",
            "不确定即拒绝",
        ),
    ),
    ExecutionUnitProfile(
        key="source_management",
        display_name="信源管理",
        unit_type="WORKFLOW",
        group_label="后台工作流",
        work_unit="发现/审计任务",
        role="信源发现、探测、绑定/解绑、健康与覆盖度审计",
        triggers=("EVENT", "SCHEDULER", "API", "WRITE_AUTO"),
        model_policy="后台信源管理模型",
        outputs=(
            "data_sources",
            "domain_sources",
            "source_binding_events",
            "background_jobs",
        ),
        visibility=("source_need", "信源库", "绑定与覆盖率"),
        boundaries=(
            "WEB_MONITOR 创建与全局删除需人工",
            "用户绑定信源不自动解绑",
            "不删除全局信源",
        ),
    ),
    ExecutionUnitProfile(
        key="graph_completion",
        display_name="图谱补全",
        unit_type="WORKFLOW",
        group_label="后台工作流",
        work_unit="补全任务",
        role="图谱补全：BRIDGE 孤岛定位 + ENRICH 领域补全",
        triggers=("EVENT", "API", "WRITE_AUTO"),
        model_policy="后台补全模型",
        outputs=(
            "is_inferred=1 entities",
            "is_inferred=1 relations",
            "inference_rationale",
        ),
        visibility=(
            "孤岛实体与原文证据",
            "同领域锚点",
            "领域元数据与图谱摘要",
        ),
        boundaries=(
            "只写 AI_INFERRED",
            "不生成 evidence_links",
            "实线只能来自证据校验通过的关系候选",
            "ENRICH 必须经用户 Action 确认",
        ),
    ),
    ExecutionUnitProfile(
        key="briefing",
        display_name="简报生成",
        unit_type="WORKFLOW",
        group_label="后台工作流",
        work_unit="知识条目",
        role="按领域生成每日情报增量与认知演化摘要",
        triggers=("SCHEDULER", "API"),
        model_policy="启动默认模型",
        outputs=("briefings 不可变快照",),
        visibility=(
            "当日 VERIFIED/AI_INFERRED/待确认知识投影",
            "候选变化、信源变化、自动任务结果",
        ),
        boundaries=(
            "不读聊天记录",
            "不向 Atlas 汇报",
            "不把待确认或推断写成事实",
        ),
    ),
    ExecutionUnitProfile(
        key="domain_profile",
        display_name="领域画像补齐",
        unit_type="MODEL_TASK",
        group_label="其他模型调用",
        work_unit="任务",
        role="为存量领域一次性补齐研究画像",
        triggers=("STARTUP", "SCHEDULER"),
        model_policy="启动默认模型",
        outputs=("seed_domains 画像字段（存量补齐）",),
        visibility=("领域名称", "订阅信源", "当前画像"),
        boundaries=(
            "仅用于存量补齐",
            "不创建或晋升领域",
            "不写图谱",
        ),
    ),
    ExecutionUnitProfile(
        key="domain_name_review",
        display_name="名称 AI 评审",
        unit_type="MODEL_TASK",
        group_label="其他模型调用",
        work_unit="评审",
        role="只读评估拟用名称的贴合度、重叠与风险",
        triggers=("API",),
        model_policy="启动默认模型",
        outputs=("domain name review assessment（只读，不落库）",),
        visibility=("拟用名称", "领域元数据", "其它领域摘要"),
        boundaries=(
            "建议不是裁决",
            "不写库",
            "超时或失败时降级为格式校验",
        ),
    ),
    ExecutionUnitProfile(
        key="embedding",
        display_name="向量化",
        unit_type="MODEL_SERVICE",
        group_label="其他模型调用",
        work_unit="批次/文本",
        role="向量模型服务：实体索引、语义查重与图谱语义搜索向量",
        triggers=("SCHEDULER", "EVENT", "API"),
        model_policy="向量模型",
        outputs=(
            "entity_embeddings",
            "candidate/domain vectors",
            "query vectors",
        ),
        visibility=(
            "实体名称/别名/类型/自定义定义",
            "候选名称",
            "查询文本",
        ),
        boundaries=(
            "不生成文本",
            "不写业务事实",
            "向量仅存本地",
        ),
    ),
)

EXECUTION_UNIT_BY_KEY: dict[str, ExecutionUnitProfile] = {
    unit.key: unit for unit in EXECUTION_UNITS
}

EXECUTION_UNIT_BY_DISPLAY_NAME: dict[str, ExecutionUnitProfile] = {
    unit.display_name: unit for unit in EXECUTION_UNITS
}
