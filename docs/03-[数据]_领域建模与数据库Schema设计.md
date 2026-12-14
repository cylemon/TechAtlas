> Schema 依据：《01 产品需求规格说明书》《04 执行单元编排与业务场景全景》《05 执行单元工作流与Prompt契约》。
>
> 2026-12-11 Phase 7 收官：候选领域只保留 `status` 生命周期，`curation_status` / `promotion_status` 已删除；新增 `proposal_judgments`、`knowledge_integrations` 与 `entities/relations.judgment_id`。`fact_check_records`、`INTEL_SUBMISSION`、`DOMAIN_CURATION` 仅作为历史数据保留，不再写入新记录。旧投喂与图谱新建 Action 已退役；候选知识由信源抽取/对话提案创建，整合预览确认后才写图。

> 本轮更新说明：领域创建统一收敛到候选领域（领域提案中心），新增领域策展/信源管理相关字段与任务。**P0–P6 已落地**候选卡字段（含 `source_need_json`、`origin_context_json`、`source_plan_json`）、迁移/回填、候选卡编辑/硬删除/确认创建、LLM `DOMAIN_CURATION`、Atlas 候选工具与领域侦察自动入队、候选提案中心前端，`SOURCE_DISCOVERY`/`SOURCE_AUDIT`、`source_rejections_json`、信源方案建议 ID/来源与审计事件，种子卡只读、`DOMAIN_REVISION` 章程/信源修订与 `RESUME` 审计事件，以及 `source.max_audits_per_day` 每日审计配额。旧手动创建 API 与旧 promote/dismiss 接口已移除；格局复盘功能已移除，底层领域/候选表保留。本轮新增 `domain_embeddings` 领域向量缓存、`GRAPH_BRIDGE` 任务、候选 `duplicate_hints`（存于 `origin_context_json`）与简报 `automation_changes` 板块；领域画像补齐仅保留存量一次性补齐。本轮进一步落地：`source.min_quality_score` 仍作为内部配置键但不在治理 API 暴露；简报支持整期硬删除，表结构不变。

## 一、 领域模型概览

围绕 Phase 1 “自动化科技情报获取、领域动态扩展、结构化技术图谱构建与简报投影”，系统核心领域划分为七大聚合/子域：   

1. **领域提案与动态扩展域（Domain Proposal & Evolution）**：管理种子技术领域（`seed_domains`）与统一的候选领域（`candidate_domain_pool`，领域提案中心）。候选来源包括用户对话与领域侦察；候选卡可编辑，用户确认后才创建正式领域；忽略即硬删除，不保留墓碑，未来可重新发现。候选是否创建/晋升由用户裁决，不以独立信源数（DF）作为自动晋升门槛。   
2. **多源采集、信源管理与主动投喂域（Ingestion, Source Management & HITL Gate）**：管理全局采集信源库（`data_sources`）、领域与信源的订阅绑定及健康/覆盖指标（`domain_sources`、`source_binding_events`）、按领域的采集处理账本（`source_domain_processing`）、抓取任务（`ingestion_jobs`），以及历史投喂校验审计记录（`fact_check_records`，只读）。信源由信源管理在受控范围内自动发现、校验、绑定与解绑，人工设置页保留最终控制。   
3. **混合本体图谱域（Hybrid Knowledge Graph）**：以有向属性多关系图为核心，支持“核心强类型 + `CUSTOM_*` 兜底”及“事实节点/连边 vs. `AI_INFERRED` 推断节点/连边”的严格区分与孤岛状态管理。   
4. **溯源证据与治理参数域（Provenance & Governance Config）**：通过多对多关联表将图谱实体/关系绑定至客观信源与原文片段（`evidence_links`），并将领域侦察单条内容候选领域上限、信源管理阈值/配额纳入可调参数表（`system_configs`）；支持来源数仅作展示，不参与候选领域创建/晋升判定。   
5. **模型供应商与本地密钥域（Model Provider & Key Vault）**：管理多供应商端点、加密密钥、模型勾选与全局启动默认模型（`llm_providers`、`llm_models`、`system_configs`），以及检索与核验工具（`search_tools`）；密钥仅在本机加密存储。   
6. **Atlas 对话与能力动作域（Conversation & Actions）**：持久化 Atlas 悬浮球的会话、可见消息与待确认动作（`atlas_sessions`、`atlas_messages`、`atlas_actions`），支撑历史会话列表、上下文恢复、单条会话删除、提案回执、系统事件与历史动作审计。   
7. **简报与后台长任务域（Briefing & Background Jobs）**：管理按领域分刊的简报期号（`briefings`）、append-only 条目（`briefing_entries`）与跨模块长任务进度（`background_jobs`，覆盖领域/知识判断、候选知识整合、领域画像补齐、信源发现/审计、领域补全与领域按需采集）；简报是业务表投影的增量条目流，当日直播、过本地日冻结，长任务只记录进度与结果，不作为第二套任务系统。   

**术语约定（避免 `source` 重载）**：`data_source` / `channel` 指全局采集信源（`data_sources`），其 ID 统一称为 `data_source_id`（表内）或 `channel_id`（`sources.channel_id` 等引用处）；`evidence_source` 指证据记录（`sources`），其 ID 统一称为 `evidence_source_id`。下文不再用裸 `source_id` 指代两者之一。

## 二、 数据库 Schema 设计

### 1. 图谱核心表/模型（`entities` & `relations` & `entity_embeddings`）

#### 节点表：`entities`

支持五类核心节点（`CONCEPT`、`TECHNIQUE`、`TOOL`、`APPLICATION`、`BENCHMARK`）与开放兜底 `CUSTOM_ENTITY`；支持校准信息审计、候选知识状态及孤岛/推断标记。   

SQL

```
CREATE TABLE entities (
    id                  TEXT PRIMARY KEY,              -- 节点全局唯一标识（如 UUID 或 ent_xxxx）
    domain_id           TEXT NOT NULL,                 -- 所属主领域 ID（关联 seed_domains.id）
    name                TEXT NOT NULL,                 -- 规范化实体名称
    normalized_name     TEXT NOT NULL,                 -- 归一化去重键（小写/去空白标点，用于同领域跨信源 Upsert 合并）
    aliases_json        TEXT DEFAULT '[]',             -- 别名列表 JSON 数组

    -- 混合本体与自定义扩展字段（不设硬编码 CHECK，由 backend/app/ontology.py 在运行时校验核心类型与 CUSTOM_ENTITY 兜底类型）
    entity_type         TEXT NOT NULL,                 -- 核心类型（CONCEPT/TECHNIQUE/TOOL/APPLICATION/BENCHMARK）或 CUSTOM_ENTITY
    is_custom           BOOLEAN NOT NULL DEFAULT 0,  -- 是否为自定义兜底类型（entity_type='CUSTOM_ENTITY' 时为 1）
    custom_label        TEXT,                        -- 自定义语义标签（如“专用算力芯片”）
    custom_definition   TEXT,                        -- 自定义类型/实体定义说明

    -- 抗幻觉、推断与状态流转字段
    is_inferred         BOOLEAN NOT NULL DEFAULT 0,  -- 是否为缺失路径/领域级 AI 推理补全生成的推断节点（AI_INFERRED）
    inference_rationale TEXT,                        -- 推断依据/路径说明（仅 is_inferred=1 时填写）
    is_orphan           BOOLEAN NOT NULL DEFAULT 0,  -- 是否为当前领域内无连边的“待连接孤岛节点”
    is_root             BOOLEAN NOT NULL DEFAULT 0,  -- 是否为领域根节点（每个领域创建时自动生成，作为画布锚点）
    confidence_score    REAL NOT NULL DEFAULT 0.0    -- 归一化校准置信度 C ∈ [0, 1]
                            CHECK (confidence_score >= 0.0 AND confidence_score <= 1.0),
    self_consistency    REAL,                        -- 自洽性得分（低温度多次采样一致率）
    evidence_grounding  REAL,                        -- 原文证据锚定度得分
    ontology_alignment  REAL,                        -- 本体匹配清晰度得分
    status              TEXT NOT NULL DEFAULT 'VERIFIED' -- VERIFIED=已确认并进入图谱；PENDING_ADMISSION=等待用户确认的知识候选；REJECTED=历史失效记录
                            CHECK (status IN ('VERIFIED', 'PENDING_ADMISSION', 'REJECTED')),

    created_at          DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at          DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY (domain_id) REFERENCES seed_domains(id)
);

CREATE UNIQUE INDEX idx_entities_domain_norm_name ON entities(domain_id, normalized_name);
CREATE INDEX idx_entities_domain_status ON entities(domain_id, status);
CREATE INDEX idx_entities_orphan ON entities(domain_id, is_orphan);
```

#### 关系边表：`relations`

支持九类技术关系（`DEPENDS_ON`、`OPTIMIZES`、`COMBINES_WITH`、`EVOLVES_FROM`、`APPLIES_TO`、`EVALUATED_ON`、`IS_A`、`PART_OF`、`USES`）、一类结构关系 `IN_DOMAIN`（所属领域，仅用于指向领域根节点的推断连边）与开放兜底 `CUSTOM_RELATION`，同样具备完整校准分、状态机与虚实推断标记。关系类型的中文名、方向定义与合法端点类型统一由 `backend/app/ontology.py` 提供；运行时按该契约做确定性校验，不在 SQLite 写死 `CHECK` 约束。   

SQL

```
CREATE TABLE relations (
    id                  TEXT PRIMARY KEY,              -- 关系边唯一标识
    domain_id           TEXT NOT NULL,                 -- 所属领域 ID
    source_entity_id    TEXT NOT NULL,                 -- 起点节点 ID
    target_entity_id    TEXT NOT NULL,                 -- 终点节点 ID

    -- 混合本体与自定义关系字段（不设硬编码 CHECK，由 backend/app/ontology.py 在运行时校验关系类型、方向与端点类型约束）
    relation_type       TEXT NOT NULL,
    is_custom           BOOLEAN NOT NULL DEFAULT 0,  -- 是否为自定义关系
    custom_label        TEXT,                        -- 自定义关系语义标签
    custom_definition   TEXT,                        -- 自定义关系说明

    -- 置信度、状态与防幻觉推断字段
    is_inferred         BOOLEAN NOT NULL DEFAULT 0,  -- 是否为缺失路径/领域级 AI 推断补全路径（前端展示为虚线）
    inference_rationale TEXT,                        -- 推断逻辑说明（由补全 自动生成）
    confidence_score    REAL NOT NULL DEFAULT 0.0
                            CHECK (confidence_score >= 0.0 AND confidence_score <= 1.0),
    self_consistency    REAL,
    evidence_grounding  REAL,
    ontology_alignment  REAL,
    status              TEXT NOT NULL DEFAULT 'VERIFIED' -- VERIFIED=已确认并进入图谱；PENDING_ADMISSION=等待用户确认的知识候选；REJECTED=历史失效记录
                            CHECK (status IN ('VERIFIED', 'PENDING_ADMISSION', 'REJECTED')),

    created_at          DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at          DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY (domain_id) REFERENCES seed_domains(id),
    FOREIGN KEY (source_entity_id) REFERENCES entities(id) ON DELETE CASCADE,
    FOREIGN KEY (target_entity_id) REFERENCES entities(id) ON DELETE CASCADE
);

CREATE UNIQUE INDEX idx_relations_unique_edge ON relations(domain_id, source_entity_id, relation_type, target_entity_id, COALESCE(custom_label, ''));
CREATE INDEX idx_relations_src_dst ON relations(source_entity_id, target_entity_id);
CREATE INDEX idx_relations_domain_status ON relations(domain_id, status);
```

#### 实体向量缓存：`entity_embeddings`

可重建的检索缓存，不是业务事实来源。每个实体至多一行，向量的来源文本由实体名称、别名、类型与自定义定义确定性拼接；`source_text_hash` 变化或所选模型变化时后台重新生成。搜索只读取当前所选 `provider_id + model_id` 的行，因此切换模型不会误用旧向量；删除实体时级联删除。

SQL

```
CREATE TABLE entity_embeddings (
    entity_id           TEXT PRIMARY KEY,              -- 关联 entities.id
    provider_id         TEXT NOT NULL,                 -- 生成向量的供应商 ID
    model_id            TEXT NOT NULL,                 -- 生成向量的模型 ID
    dimension           INTEGER NOT NULL,              -- 向量维度（校验一致性）
    vector_json         TEXT NOT NULL,                 -- 归一化单位向量 JSON 数组
    source_text_hash    TEXT NOT NULL,                 -- 来源文本 SHA-256，用于增量重建
    updated_at          DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY (entity_id) REFERENCES entities(id) ON DELETE CASCADE
);

CREATE INDEX idx_entity_embeddings_model ON entity_embeddings(provider_id, model_id);
```

所选向量模型、最近完成时间与最近错误保存在 `system_configs`（`embedding.model` / `embedding.last_indexed_at` / `embedding.last_error`）。`embedding.model` 只允许指向已连接供应商中已启用、未删除且 `model_kind=EMBEDDING` 的模型，不要求该模型被勾选为对话模型；移除配置时清空全部 `entity_embeddings` 与 `domain_embeddings`。

#### 领域向量缓存：`domain_embeddings`

用于“疑似已有领域”提示，不是业务事实来源。每个领域至多一行，来源文本由领域名称、别名、定义、包含范围与关键词确定性拼接；模型变化或 `source_text_hash` 变化时按需重建。语义相似只产生提示，不参与自动合并或自动创建。

```sql
CREATE TABLE domain_embeddings (
    domain_id           TEXT PRIMARY KEY,              -- 关联 seed_domains.id
    provider_id         TEXT NOT NULL,
    model_id            TEXT NOT NULL,
    dimension           INTEGER NOT NULL,
    vector_json         TEXT NOT NULL,
    source_text_hash    TEXT NOT NULL,
    updated_at          DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY (domain_id) REFERENCES seed_domains(id) ON DELETE CASCADE
);

CREATE INDEX idx_domain_embeddings_model
    ON domain_embeddings(provider_id, model_id);
```

候选与领域相似阈值由 `dedupe.similarity_hint_threshold`（默认 0.90）控制，仅用于提示；精确名称/别名查重不依赖向量。向量模型未配置或调用失败时降级为纯确定性查重。

#### 画布节点位置：`graph_layouts`

用户手动拖拽后的画布排列，属于视图状态而非图谱事实。每个领域至多一行，整张坐标表以 JSON 保存；实体/关系变化不影响该行。前端拖拽结束时整表覆盖写入，空对象表示重置；清理浏览器数据或更换浏览器后仍可恢复。

```sql
CREATE TABLE graph_layouts (
    domain_id           TEXT PRIMARY KEY,              -- 关联 seed_domains.id
    positions_json      TEXT NOT NULL DEFAULT '{}',    -- { "ent_xxx": {"x": 12.5, "y": -34} } 绝对画布坐标
    updated_at          DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY (domain_id) REFERENCES seed_domains(id)
);
```

### 2. 溯源与校验记录表（`sources`、`evidence_links`、`fact_check_records`）

满足 NFR-1 “双向抗幻觉与可溯源性”：客观信源独立成表，通过 `evidence_links` 与节点/关系多对多绑定；知识提案的用户逐字证据与联网证据也写入 `sources` / `evidence_links`。`fact_check_records` 仅为历史投喂记录保留，当前代码不再写入新记录。   

#### 信源主表：`sources`

SQL

```
CREATE TABLE sources (
    id                  TEXT PRIMARY KEY,              -- 信源唯一标识
    channel_id          TEXT,                        -- 首见采集渠道 ID（对话投喂与检索工具产出可为空；适配器采集时等于 data_sources.id）
    source_kind         TEXT NOT NULL CHECK (
                            source_kind IN ('ARXIV', 'SEMANTIC_SCHOLAR', 'RSS_ATOM', 'GITHUB_TOPIC', 'WEB_MONITOR', 'WEB_PAGE', 'USER_DIALOGUE')
                        ),                             -- 信源类型；与 data_sources.adapter_type 共用 SourceKind 枚举值
    external_id         TEXT,                        -- 外部唯一编号（如 arXiv ID: 2601.12345、GitHub repo/commit ID）
    title               TEXT,                        -- 文献标题 / 文章标题 / 对话摘要标题
    url                 TEXT,                        -- 权威原始链接
    published_at        DATETIME,                    -- 原始发布时间
    release_level       TEXT CHECK (release_level IN ('MAJOR', 'MINOR', 'PATCH')),
                                                    -- GitHub Release 版本级别；非发布条目为空
    raw_content_hash    TEXT NOT NULL,               -- 原文/摘要哈希，用于去重与防篡改；写入时必须计算
    raw_excerpt         TEXT,                        -- 原文摘要或关键段落缓存（支持本地优先查阅）
    retention_state     TEXT NOT NULL DEFAULT 'ACTIVE'
                            CHECK (retention_state IN ('ACTIVE', 'EXCERPT_PURGED')),  -- 片段留存状态
    excerpt_purged_at   DATETIME,                    -- 片段清空时间
    saved_by_user       BOOLEAN NOT NULL DEFAULT 0,  -- 用户从溯源抽屉收藏；收藏片段不清理
    fetched_at          DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY (channel_id) REFERENCES data_sources(id) ON DELETE SET NULL
);

CREATE UNIQUE INDEX idx_sources_kind_ext ON sources(source_kind, external_id) WHERE external_id IS NOT NULL;
CREATE UNIQUE INDEX idx_sources_kind_url ON sources(source_kind, url)
    WHERE external_id IS NULL AND url IS NOT NULL;
CREATE UNIQUE INDEX idx_sources_kind_hash ON sources(source_kind, raw_content_hash);
CREATE INDEX idx_sources_url ON sources(url);
CREATE INDEX idx_sources_channel ON sources(channel_id);
CREATE INDEX idx_sources_retention ON sources(retention_state, saved_by_user);
```

留存规则：无 `evidence_links`、未入候选、未收藏的 `raw_excerpt` 保留 **30 天**；到期由清理作业清空并置 `EXCERPT_PURGED`、写 `excerpt_purged_at`。`sources` 索引、处理状态与 `evidence_links` / `evidence_quote` 永久保留。收藏入口固定在**溯源抽屉**，信源列表只展示留存状态，不提供收藏操作。当前实现中清理调度器默认每小时检查一次，跳过仍有 `PENDING` / `RUNNING` 或未耗尽自动重试次数（`attempts < 3`）的 `FAILED` 处理行的信源；自动重试耗尽的 `FAILED` 行只作为处理账本墓碑，不再阻止片段按 30 天窗口清理。用户取消收藏后若仍无证据且未入候选，片段重新进入 30 天清理窗口。提供仅在无 `evidence_links` 引用时允许的显式删除接口；存在证据引用返回 409，需先处理关联节点/关系。删除会级联处理账本并清理候选支持来源引用，仍可能导致后续抓取重复入库，因此不作为默认清理手段。

去重与 upsert：写入前按以下优先级查找，未命中则继续下一级：① `external_id` 非空时按 `(source_kind, external_id)`；② `url` 非空时按 `(source_kind, url)`；③ 按 `(source_kind, raw_content_hash)`；都未命中才插入。命中前两类时，内容哈希未变仅刷新 `fetched_at`；若原片段已被留存清理清空且本次抓取带回摘要，则同时恢复 `raw_excerpt` 并置回 `retention_state='ACTIVE'`。哈希变化则更新 `title/url/published_at/raw_excerpt/raw_content_hash/fetched_at`，同时恢复 `ACTIVE` 并清空 `excerpt_purged_at`，保留原 `id` 与首个 `channel_id`；若命中记录的 `channel_id` 为空且当前来源为有效采集渠道，回填该 `channel_id`，已有非空 `channel_id` 不覆盖。若新哈希与另一条记录冲突，按哈希重复处理：不更新匹配记录、不新建、不触发内容抽取，仅刷新匹配记录的 `fetched_at` 并记录告警日志。仅命中哈希时视为同一内容，保留首见记录与已有 `channel_id`（为空时可回填当前有效采集渠道），不新建。空字符串 `external_id` 在落库前归一为 `NULL`。同一 `source_kind` 下，同一内容由多个采集渠道抓取时只保留首见渠道，不重复建 `sources`；跨 `source_kind` 的重复内容允许并存，以保留不同采集方式的溯源。

处理与分发：新建记录、内容哈希变化的记录，以及哈希未变的重复条目，都会为当前抓取信源绑定且尚无 `source_domain_processing` 记录的激活领域补建 `PENDING` 行；内容哈希变化时，额外将当前信源绑定领域的已有处理行重置为 `PENDING`（`attempts` 清零、`last_error` 与 `next_retry_at` 置空），以便按新内容重新抽取；哈希未变的重复条目只补建缺失行，不重置已 `DONE`/`SKIPPED` 的领域。新建领域或新增订阅不主动回溯历史，下一次该信源抓取时适配器返回窗口内尚未处理的条目会补处理。检索工具产出使用 `WEB_PAGE` 且 `channel_id` 为空，对话投喂使用 `USER_DIALOGUE`。跨渠道重复时 `sources.channel_id` 仍保留首见渠道，后续渠道只补齐处理行，不改变首见归属；候选支持来源按首见 `channel_id` 展示，仅作参考。

证据快照说明：内容哈希变化时 `sources.raw_excerpt` 原地更新，既有 `evidence_links.evidence_quote` 作为独立片段保留，但不保证仍能在新 `raw_excerpt` 中逐字命中；本版接受该限制，如需严格版本化，后续可为 `sources` 增加版本表或在 evidence 中保存原文快照。

`SourceKind` 统一枚举：`ARXIV | SEMANTIC_SCHOLAR | RSS_ATOM | GITHUB_TOPIC | WEB_MONITOR | WEB_PAGE | USER_DIALOGUE`。`data_sources.adapter_type` 只允许前 5 个采集适配器值，`sources.source_kind` 允许全部 7 个值；采集适配器直接以 `adapter_type` 写入 `source_kind`，检索工具写 `WEB_PAGE`，对话投喂写 `USER_DIALOGUE`，不再做二次映射。

#### 证据绑定表：`evidence_links`

将图谱中的 `ENTITY` 或 `RELATION` 绑定到具体 `sources` 记录及原文支撑片段。   

SQL

```
CREATE TABLE evidence_links (
    id                  TEXT PRIMARY KEY,
    target_type         TEXT NOT NULL CHECK (target_type IN ('ENTITY', 'RELATION')),
    target_id           TEXT NOT NULL,                 -- 指向 entities.id 或 relations.id
    evidence_source_id  TEXT NOT NULL,                 -- 指向 sources.id（证据记录）
    evidence_quote      TEXT,                        -- 原文证据片段或对话核验依据摘录
    verification_url    TEXT,                        -- 交叉核验佐证链接（如对话投喂检索到的权威链接）
    created_at          DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY (evidence_source_id) REFERENCES sources(id) ON DELETE CASCADE
);

CREATE INDEX idx_evidence_target ON evidence_links(target_type, target_id);
CREATE INDEX idx_evidence_source ON evidence_links(evidence_source_id);
```

#### 对话式主动投喂校验记录表：`fact_check_records`

记录 FR-2.2 的前置双重校验结果（事实准确性验证、提取价值评估、分级处置动作及用户裁决）。   

SQL

```
CREATE TABLE fact_check_records (
    id                  TEXT PRIMARY KEY,
    session_id          TEXT,                        -- 对话会话 ID（外键关联 atlas_sessions.id，会话删除时级联删除，见 §6）
    user_input_text     TEXT NOT NULL,                 -- 用户原始输入文本/链接描述
    evidence_source_id  TEXT,                        -- 关联生成的证据记录 ID（入库后回填）

    -- 两步前置校验结果
    fact_check_verdict  TEXT NOT NULL CHECK (
                            fact_check_verdict IN ('PASSED', 'SUSPICIOUS_OR_ERROR', 'UNVERIFIED')
                        ),                             -- 事实核查结论
    fact_check_notes    TEXT,                        -- 疑似错误点及联网/图谱客观依据说明
    value_verdict       TEXT NOT NULL CHECK (
                            value_verdict IN ('HIGH_VALUE', 'LOW_VALUE_OR_DUPLICATE')
                        ),                             -- 提取价值与新颖性评估结论
    value_notes         TEXT,                        -- 价值评估说明或重复节点 ID 提示

    -- 分级处置与用户确认状态（HOLD_FOR_USER_CONFIRM 为待确认中间态，用户决策后覆盖为最终值）
    decision_action     TEXT NOT NULL CHECK (
                            decision_action IN (
                                'RECOMMEND_INGEST', 'HOLD_FOR_USER_CONFIRM',
                                'CONFIRM_INGEST', 'CONFIRM_CORRECTED',
                                'SKIPPED', 'FORCED_INGEST'
                            )
                        ),
    corrected_text      TEXT,                        -- 用户确认修正后的标准表述；CONFIRM_CORRECTED 时必填
    user_confirmed      BOOLEAN,                     -- 用户是否确认修正/强制入库
    created_at          DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY (session_id) REFERENCES atlas_sessions(id) ON DELETE CASCADE,
    FOREIGN KEY (evidence_source_id) REFERENCES sources(id) ON DELETE SET NULL
);
```

> 注：`session_id` 外键指向 §6 的 `atlas_sessions` 表；SQLAlchemy 元数据会按依赖顺序建表，删除会话时该校验记录级联删除。

### 3. 领域、采集渠道与任务配置表（`seed_domains`、`data_sources`、`ingestion_jobs`、`domain_sources`、`source_domain_processing`、`candidate_domain_pool`、`candidate_origin_domains`）

#### 种子领域配置表：`seed_domains`

领域创建统一通过候选领域完成：用户确认候选卡后，由确定性 provisioning 服务创建种子领域、根节点与信源订阅。创建后名称不可修改；种子领域卡只读，仅保留启用/停用、删除与“采集并分析”，不再提供“检查信源”“信源记录”“请求调整”。领域定义与信源绑定由领域判断生成并写入候选卡，用户可在“查看”弹层中编辑；范围、别名、关键词、核心问题仍由模型内部生成用于信源发现与画像，但不进入候选卡用户界面。创建后的调整在领域演化页直接编辑；`DOMAIN_REVISION` 已退役。新领域不再单独生成 `DOMAIN_PROFILE` Job，候选卡中的领域定义即首版画像；该 Job 仅用于存量领域启动时一次性补齐，已移除手动重新生成入口。   

SQL

```
CREATE TABLE seed_domains (
    id                  TEXT PRIMARY KEY,
    name                TEXT NOT NULL UNIQUE,          -- 标准领域名（如 "AI Agents"、"具身智能"）；创建后不可修改
    normalized_name     TEXT NOT NULL,                 -- 归一化去重键（忽略空白、大小写、标点）
    description         TEXT,                          -- 领域定义（2–4 句）
    aliases_json        TEXT NOT NULL DEFAULT '[]',    -- 中英文别名、缩写、旧称、用户常用叫法
    scope_includes_json TEXT NOT NULL DEFAULT '[]',    -- 包含的子主题/范围
    scope_excludes_json TEXT NOT NULL DEFAULT '[]',    -- 明确排除的相邻概念/边界
    keywords_json       TEXT NOT NULL DEFAULT '[]',    -- 领域关键词 JSON 数组
    core_questions_json TEXT NOT NULL DEFAULT '[]',    -- 核心追踪问题 JSON 数组
    name_basis          TEXT,                          -- 标准命名依据（学术/行业术语来源）
    creation_source     TEXT NOT NULL DEFAULT 'MIGRATION'
                            CHECK (creation_source IN ('CONVERSATION', 'SCOUT', 'MIGRATION')),
    created_from_candidate_id TEXT,                    -- 创建来源候选卡；仅审计，不设外键
    charter_version     INTEGER NOT NULL DEFAULT 1,    -- 领域章程版本
    onboarding_status   TEXT NOT NULL DEFAULT 'READY'
                            CHECK (onboarding_status IN ('READY', 'PENDING_SOURCES', 'SOURCE_REVIEW')),
    source_rejections_json TEXT NOT NULL DEFAULT '[]', -- 用户拒绝/解绑的信源键；阻止后台重复添加（P1 起与 source_rejections 双写）
    required_categories_json TEXT NOT NULL
                            DEFAULT '["OFFICIAL","CODE","MEDIA","COMMUNITY"]',
                                                    -- 领域要求的覆盖类别；覆盖矩阵按此检查缺口
    is_active           BOOLEAN NOT NULL DEFAULT 1,    -- 人工生命周期：停用后停止抓取/抽取，已有图谱保留只读
    accent_color        TEXT,                          -- 领域调色板色值；晋升时从候选卡继承，用于简报条目竖条与领域切换圆点
    created_at          DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at          DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE UNIQUE INDEX idx_seed_domains_normalized_name ON seed_domains(normalized_name);
CREATE INDEX idx_seed_domains_onboarding ON seed_domains(onboarding_status, is_active);
```

领域名称是图谱与证据的归属标识，创建后不再接受改名；标准名与别名在候选卡阶段由用户最终确认。`accent_color` 从固定调色板中分配：候选卡创建时随机取一个未被占用的颜色，晋升创建种子领域时原样继承；存量领域与候选在迁移时回填。颜色只用于视觉标识，不参与业务判定，也不随领域停用改变。候选创建/晋升时若名称是已有领域名称的“更窄”版本（例如已有 `AI Agents` 时输入 `Agent`），服务端返回冲突并提示直接使用已有领域，避免误建语义重复的领域。`is_active` 是人工生命周期字段；`onboarding_status` 由系统/信源管理维护，用于表达“已创建但信源尚待配置/审查”，两者不得混用。`created_from_candidate_id` 仅用于审计；删除来源候选不级联删除领域。存量领域迁移时补 `creation_source='MIGRATION'`、`charter_version=1`，按现有信源情况置 `onboarding_status=READY/PENDING_SOURCES`；不强制改名，别名可后续由用户/工作流补充。

#### 全局采集信源表：`data_sources`

支持信源全生命周期管理（增、删、改、停/启与抓取状态查看）、采集频率及多协议适配器参数（arXiv、Semantic Scholar、RSS、GitHub、网页监控等）。系统设置页是人工最终控制面；信源管理可在受控范围内自动发现、校验、创建、绑定与解绑信源，并维护健康/覆盖状态。信源是**全局共享资产**，不直接归属某一领域；领域与信源通过 `domain_sources` 多对多订阅。**采集频率只由信源侧决定**，同一信源绑定多个领域时共用同一采集节奏。`adapter_type` 与 `sources.source_kind` 共用 `SourceKind` 枚举值；搜索 API（如 Tavily）不属于采集信源，归入“检索与核验”工具配置。同一信源同时只允许一条 `PENDING`/`RUNNING` 的 `ingestion_jobs`；存在活跃任务时调度器跳过，修改端点/适配器配置/抓取频率与删除信源返回 409 `SOURCE_BUSY`，仅名称与启停状态可随时修改；`PAUSED` 在当前任务结束后生效。信源管理不删除全局信源，只停用/退役/解绑；`WEB_MONITOR` 创建仍需人工确认。用户编辑 自动创建的信源时置 `auto_managed=0`，后续信源管理不覆盖用户配置。存量 `data_sources` 迁移时统一置 `created_by='USER'`、`auto_managed=0`、`validation_status='UNVERIFIED'`。   

SQL

```
CREATE TABLE data_sources (
    id                  TEXT PRIMARY KEY,
    name                TEXT NOT NULL,                 -- 信源名称（允许重复；领域订阅选择器展示端点摘要区分）
    adapter_type        TEXT NOT NULL CHECK (
                            adapter_type IN ('ARXIV', 'SEMANTIC_SCHOLAR', 'RSS_ATOM', 'GITHUB_TOPIC', 'WEB_MONITOR')
                        ),                             -- 协议适配器类型；与 sources.source_kind 共用 SourceKind 枚举值
    endpoint_or_query   TEXT NOT NULL,                 -- arXiv 查询表达式、RSS URL、GitHub Topic/Repo 或监控网址
    adapter_config_json TEXT NOT NULL DEFAULT '{}',    -- 适配器扩展配置（字段映射、CSS/XPath 规则、标签过滤）；按类型使用强类型 Schema
    source_category     TEXT NOT NULL DEFAULT 'MEDIA'
                            CHECK (source_category IN ('OFFICIAL', 'ACADEMIC', 'CODE', 'MEDIA', 'COMMUNITY', 'STANDARD')),
                                                    -- 覆盖类别；创建时由确定性分类器推断，可人工覆盖
    authority_tier      TEXT NOT NULL DEFAULT 'NORMAL'
                            CHECK (authority_tier IN ('PRIMARY', 'NORMAL')),
                                                    -- 权威级别；OFFICIAL/ACADEMIC/STANDARD 默认 PRIMARY
    topics_json         TEXT NOT NULL DEFAULT '[]',    -- 人工/目录写入的主题标签，用于类别缺口匹配
    fetch_interval_sec  INTEGER NOT NULL DEFAULT 21600
                            CHECK (fetch_interval_sec >= 60), -- 抓取频率（秒，最小 60，默认 6 小时）；同一信源只有唯一频率
    status              TEXT NOT NULL DEFAULT 'ACTIVE'
                            CHECK (status IN ('ACTIVE', 'PAUSED')), -- 启停状态；PAUSED 不参与定时采集
    created_by          TEXT NOT NULL DEFAULT 'USER'
                            CHECK (created_by IN ('USER', 'WORKFLOW')), -- 信源创建来源
    auto_managed    BOOLEAN NOT NULL DEFAULT 0,    -- 是否由信源管理主导管理
    validation_status   TEXT NOT NULL DEFAULT 'UNVERIFIED'
                            CHECK (validation_status IN ('VALID', 'UNVERIFIED', 'FAILED', 'PENDING')),
    quality_score       REAL CHECK (quality_score IS NULL OR (quality_score >= 0.0 AND quality_score <= 1.0)),
    last_validated_at   DATETIME,                      -- 最近一次探测/相关性采样时间
    retired_at          DATETIME,                      -- 信源管理退役时间（不删除全局信源）
    retire_reason       TEXT,
    last_attempt_at     DATETIME,                      -- 最近一次抓取尝试（成功或失败）
    last_fetched_at     DATETIME,                      -- 最近一次成功抓取
    last_error          TEXT,                          -- 最近一次失败原因；成功后清空
    consecutive_failures INTEGER NOT NULL DEFAULT 0,   -- 连续失败次数，用于退避重试与诊断阈值
    consecutive_empty_fetches INTEGER NOT NULL DEFAULT 0, -- 连续成功抓取但零条结果次数，用于采集诊断
    created_at          DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at          DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE UNIQUE INDEX idx_datasources_endpoint ON data_sources(adapter_type, endpoint_or_query);
CREATE INDEX idx_datasources_status ON data_sources(status);
CREATE INDEX idx_datasources_due ON data_sources(status, last_attempt_at);
CREATE INDEX idx_datasources_managed ON data_sources(auto_managed, validation_status);
CREATE INDEX idx_datasources_category ON data_sources(source_category, authority_tier);
```

唯一索引约定：同一 `adapter_type + endpoint_or_query` 视为同一信源；如需对同一网页配置不同抽取规则，应使用不同查询/端点，或在后续版本引入 `adapter_config_hash` 扩展唯一键。

扩展性约定：当前 `adapter_type` / `source_kind` 的 `CHECK` 为 Phase 1 固定枚举；新增适配器类型需先评估 SQLite 表重建迁移，或按本体类型同样改为应用层 `SourceKind` 注册表校验。`adapter_config_json` 不得存放密钥；需要鉴权的适配器必须接入加密凭据存储，不得把 token 写入配置 JSON。

#### 抓取任务表：`ingestion_jobs`

记录每个采集信源的异步抓取任务，为任务状态查询提供 `job_id`，并为调度器提供同源互斥与崩溃恢复依据。任务由调度器按信源采集频率创建；领域卡片“采集并分析”也会创建 `MANUAL` 任务，并通过 `refresh_domain_id` 限定分发目标。

SQL

```
CREATE TABLE ingestion_jobs (
    id                  TEXT PRIMARY KEY,              -- 任务 ID（job_xxxx）
    data_source_id      TEXT NOT NULL,                 -- 关联 data_sources.id
    refresh_domain_id   TEXT,                          -- 领域按需采集目标；为空表示普通定时抓取
    trigger_source      TEXT NOT NULL CHECK (
                            trigger_source IN ('SCHEDULER', 'MANUAL')
                        ),                             -- 任务来源；SCHEDULER 定时触发，MANUAL 由领域卡片人工触发
    status              TEXT NOT NULL DEFAULT 'PENDING'
                            CHECK (status IN ('PENDING', 'RUNNING', 'COMPLETED', 'FAILED', 'CANCELLED')),
    raw_item_count      INTEGER NOT NULL DEFAULT 0,    -- 适配器本次返回条目数
    new_source_count    INTEGER NOT NULL DEFAULT 0,    -- 新建 sources 记录数
    dispatched_count    INTEGER NOT NULL DEFAULT 0,    -- 新建/补齐的 source_domain_processing 行数
    error_message       TEXT,
    created_at          DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
    started_at          DATETIME,
    finished_at         DATETIME,
    FOREIGN KEY (data_source_id) REFERENCES data_sources(id) ON DELETE CASCADE,
    FOREIGN KEY (refresh_domain_id) REFERENCES seed_domains(id) ON DELETE SET NULL
);

CREATE UNIQUE INDEX idx_ingestion_jobs_active
    ON ingestion_jobs(data_source_id)
    WHERE status IN ('PENDING', 'RUNNING');
CREATE INDEX idx_ingestion_jobs_status ON ingestion_jobs(status, created_at);
CREATE INDEX idx_ingestion_jobs_refresh_domain
    ON ingestion_jobs(refresh_domain_id, status);
```

关键规则：

- **同源互斥**：部分唯一索引保证同一信源同时只有一条 `PENDING`/`RUNNING` 任务；调度器跳过活跃任务。
- **状态更新**：任务进入 `RUNNING` 时更新 `data_sources.last_attempt_at`；成功置 `COMPLETED` 并更新 `last_fetched_at`、清空 `last_error`、失败计数归零；零条结果时递增 `consecutive_empty_fetches`，否则归零；失败置 `FAILED`、写 `error_message`，同时写 `data_sources.last_error` 并递增 `consecutive_failures`。
- **崩溃恢复**：应用启动时将遗留的 `RUNNING` 任务重置为 `PENDING` 后由 worker 重新执行；`PENDING` 任务在进程内按创建顺序消费；`refresh_domain_id` 保留，恢复后仍限定目标领域。
- **删除边界**：存在活跃任务时删除信源返回 409；无活跃任务时删除信源会级联删除该信源的历史任务。
- **按需采集语义**：`refresh_domain_id` 非空时，抓取结果只向该领域分发；绕过订阅基线，对当前窗口内尚无处理行的条目补建 `PENDING` 行（受单信源回填上限约束），内容哈希变化照常重置；其他领域不受影响。

#### 领域-信源订阅表：`domain_sources`

领域与信源为多对多关系。默认由信源管理根据候选卡/领域章程的 `source_need` 发现并绑定信源；用户可在候选卡中做最终覆盖，创建后的正式领域通过 `DOMAIN_REVISION` 调整订阅；手动绑定或确认修订后的 `bound_by='USER'` 信源不会被信源管理自动解绑。绑定仍遵循快照语义：一次保存只覆盖当前存在的信源，不包含未来新建信源；`DOMAIN_REVISION` 确认时保留的信源管理绑定转为 USER。未绑定任何激活领域或信源处于 `PAUSED` 状态时不参与定时采集。每次绑定/解绑/创建/暂停/退役/恢复写入 `source_binding_events` 审计；用户撤销最近一条信源管理操作时写入新的 USER 事件，暂停/退役撤销写 `RESUME`，不删除历史。存量 `domain_sources` 迁移时统一置 `bound_by='USER'`、`auto_managed=0`，避免新信源管理自动解绑历史订阅。   

SQL

```
CREATE TABLE domain_sources (
    domain_id           TEXT NOT NULL,
    data_source_id      TEXT NOT NULL,                 -- 指向 data_sources.id（采集渠道），不是 sources.id
    created_at          DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
    baseline_completed_at DATETIME,                    -- 首次成功抓取后写入；此前窗口内条目只记基线，不回溯处理
    bound_by            TEXT NOT NULL DEFAULT 'WORKFLOW'
                            CHECK (bound_by IN ('USER', 'WORKFLOW')),
    auto_managed        BOOLEAN NOT NULL DEFAULT 1,    -- 信源管理自动绑定/管理；用户覆盖后置 0
    last_relevant_at    DATETIME,                      -- 本信源最近一次对本领域产出相关内容的时刻
    relevant_item_count INTEGER NOT NULL DEFAULT 0,    -- 本领域 DONE/产出证据或候选的条数
    zero_relevance_streak INTEGER NOT NULL DEFAULT 0,  -- 连续 SKIPPED 次数，用于低效解绑
    coverage_status     TEXT NOT NULL DEFAULT 'PENDING'
                            CHECK (coverage_status IN ('GOOD', 'THIN', 'ZERO_RELEVANCE', 'SOURCE_FAILING', 'PENDING')),
    briefing_hit_count  INTEGER NOT NULL DEFAULT 0,   -- 该绑定为简报贡献条目的次数；审计豁免依据
    last_briefing_hit_at DATETIME,
    PRIMARY KEY (domain_id, data_source_id),
    FOREIGN KEY (domain_id) REFERENCES seed_domains(id) ON DELETE CASCADE,
    FOREIGN KEY (data_source_id) REFERENCES data_sources(id) ON DELETE CASCADE
);

CREATE INDEX idx_domain_sources_data_source ON domain_sources(data_source_id);
CREATE INDEX idx_domain_sources_coverage ON domain_sources(domain_id, coverage_status);

-- 信源绑定/解绑/创建/暂停/退役/恢复审计；解绑时删除 domain_sources 行，但保留本表事件
CREATE TABLE source_binding_events (
    id                  TEXT PRIMARY KEY,
    domain_id           TEXT,                          -- 正式领域目标；候选阶段可为空
    candidate_id        TEXT,                          -- 候选卡目标；晋升后可回填 domain_id
    data_source_id      TEXT,
    action              TEXT NOT NULL CHECK (
                            action IN ('BIND', 'UNBIND', 'CREATE', 'PAUSE', 'RETIRE', 'RESUME', 'VALIDATE')
                        ),
    actor               TEXT NOT NULL CHECK (actor IN ('USER', 'WORKFLOW', 'SYSTEM')),
    reason              TEXT,
    created_at          DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY (domain_id) REFERENCES seed_domains(id) ON DELETE CASCADE,
    FOREIGN KEY (candidate_id) REFERENCES candidate_domain_pool(id) ON DELETE CASCADE,
    FOREIGN KEY (data_source_id) REFERENCES data_sources(id) ON DELETE SET NULL
);

CREATE INDEX idx_source_binding_events_domain ON source_binding_events(domain_id, created_at);
CREATE INDEX idx_source_binding_events_candidate ON source_binding_events(candidate_id, created_at);
-- 注：本表同时引用 seed_domains 与 candidate_domain_pool；SQLAlchemy 元数据按依赖顺序建表，手写 DDL 时先建这两张表再建本表。
```

调度约定：调度器只处理 `status='ACTIVE'` 且至少绑定一个激活领域的信源；每个信源按 `last_attempt_at` 与 `retry_delay` 计算到期（`retry_delay = consecutive_failures > 0 ? min(fetch_interval_sec, 300s × 2^(consecutive_failures-1)) : fetch_interval_sec`；`last_attempt_at IS NULL` 或 `now - last_attempt_at >= retry_delay` 时到期），到期后创建一条 `trigger_source='SCHEDULER'` 的 `ingestion_jobs` 并执行；同一信源同时只允许一条 `PENDING`/`RUNNING` 任务（部分唯一索引保证）。任务进入 `RUNNING` 时更新 `last_attempt_at`；抓取成功后更新 `last_fetched_at`、清空 `last_error`、将 `consecutive_failures` 归零；失败时更新 `last_attempt_at`、`last_error` 并递增 `consecutive_failures`。落 `sources` 时 `source_kind = data_sources.adapter_type`、`channel_id = data_sources.id`，去重与 upsert 规则见 §2。订阅首次成功抓取只写入 `domain_sources.baseline_completed_at`，不为窗口内历史条目创建处理行；之后仅对基线后新建或内容哈希变化的条目为激活领域 upsert `source_domain_processing`（`PENDING`）。`run_extraction` 只消费启用领域，成功置 `DONE`，领域不相关置 `SKIPPED`，异常置 `FAILED` 并写 `attempts`/`last_error`/`next_retry_at`；每个领域每天有抽取条数预算。停用领域时，其 `PENDING`/`FAILED` 处理行立即置 `SKIPPED` 并记录“领域已停用”，重新启用不补跑停用期间积压。删除领域会级联清理该领域全部实体（含根节点与待准入/审计行）、关系、指向它们的 `evidence_links`、`briefings`、订阅关系与对应 `source_domain_processing`，取消该领域进行中的后台任务与以该领域为直接目标的待确认动作，不删除共享信源与 `sources` 原始证据；删除信源只级联删除订阅关系与历史任务，历史 `sources.channel_id` 置空以保留证据链；已抓取的 `sources` 与其处理行不被删除，已入队的处理行可继续完成（停用领域除外）。手动触发由设置页创建 `trigger_source='MANUAL'` 的 `ingestion_jobs`，同源互斥规则相同；不向 Atlas 暴露。信源管理按 `source_domain_processing` 的 `DONE` / `SKIPPED` 结果维护 `domain_sources` 的覆盖指标：连续 `zero_relevance_streak` 达到阈值、或长期无相关命中的信源管理绑定信源可被解绑；用户绑定信源只提示不自动解绑；解绑优先找到替代信源，并写入 `source_binding_events`。

#### 按领域采集处理账本：`source_domain_processing`

记录每个 `sources` 证据记录在每个领域上的抽取进度，解决跨渠道去重后的领域分发、抽取失败重试与新订阅补处理；`run_extraction` 以本表为唯一消费入口。

SQL

```
CREATE TABLE source_domain_processing (
    evidence_source_id  TEXT NOT NULL,                 -- 指向 sources.id（证据记录），不是 data_sources.id
    domain_id           TEXT NOT NULL,                 -- 指向 seed_domains.id
    status              TEXT NOT NULL DEFAULT 'PENDING'
                            CHECK (status IN ('PENDING', 'RUNNING', 'DONE', 'SKIPPED', 'FAILED')),
    route_origin        TEXT NOT NULL DEFAULT 'BINDING', -- BINDING / POOL / MANUAL_REFRESH
    attempts            INTEGER NOT NULL DEFAULT 0,    -- 已尝试抽取次数
    last_error          TEXT,                          -- 最近一次抽取失败原因
    next_retry_at       DATETIME,                      -- FAILED 行的退避重试时间
    created_at          DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at          DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY (evidence_source_id, domain_id),
    FOREIGN KEY (evidence_source_id) REFERENCES sources(id) ON DELETE CASCADE,
    FOREIGN KEY (domain_id) REFERENCES seed_domains(id) ON DELETE CASCADE
);

CREATE INDEX idx_processing_status ON source_domain_processing(status, next_retry_at);
CREATE INDEX idx_processing_domain ON source_domain_processing(domain_id, status);
```

关键规则：

- **消费入口**：采集适配器与对话投喂确认入库都先写入 `sources`，再为相关领域创建 `source_domain_processing` 行；`run_extraction` 只消费本表的 `PENDING` 与 `attempts < 3` 的到期 `FAILED` 行。
- **写入一致性**：`sources` upsert 与 `source_domain_processing` 的补建/重置在同一短事务内完成；外部抓取与 LLM 调用不得包在该事务中。
- **状态流转**：`PENDING → RUNNING → DONE / SKIPPED / FAILED`；领域相关性过滤未命中置 `SKIPPED`（终态，清空 `last_error`/`next_retry_at`），抽取/校准成功置 `DONE` 并清空 `last_error`/`next_retry_at`，异常置 `FAILED`；领域停用时排队行置 `SKIPPED` 并写停用原因。
- **重试**：`FAILED` 行按 `next_retry_at` 退避重试，`attempts` 最多 3 次（默认 300s / 900s / 1800s）；`run_extraction` 只自动消费 `attempts < 3` 的 `FAILED` 行，超过后保持 `FAILED` 并保留 `last_error`，直到内容哈希变化时按 §2 规则重置。领域卡片“采集并分析”会将该领域全部 `FAILED` 行人工重置为 `PENDING`（`attempts=0`、清空错误与重试时间），再消费有界分析预算。
- **去重**：同一 `(evidence_source_id, domain_id)` 只处理一次；哈希未变的重复抓取只补建缺失行，不重置 `DONE`/`SKIPPED`；内容哈希变化时按 §2 规则将当前信源绑定领域的处理行重置为 `PENDING`。
- **崩溃恢复**：应用启动时将遗留的 `RUNNING` 处理行重置为 `PENDING`，由 `run_extraction` 重新消费。
- **长期保留**：处理账本（含 `SKIPPED`）默认永久保留，作为“已判断过”的凭证；不随 `sources.raw_excerpt` 清理而删除，仅用户显式删除 `sources` 记录时随外键级联清理。

#### 信源覆盖辅助表：`source_mentions`、`source_domain_routes`、`source_rejections`、`source_domain_stats`

`sources.channel_id` 只记录首次抓取渠道；多源共振需要完整渠道集合，因此每次 upsert 都向 `source_mentions` 写入 `(source, data_source)` 提及。`source_domain_routes` 保存兜底池的确定性路由决策（影子模式只写 `selected=0`，不创建处理行）；`source_rejections` 保存用户/工作流拒绝的稳定键；`source_domain_stats` 汇总核心与池路由的命中/价值计数，池路由不伪造 `domain_sources` 行。

```sql
CREATE TABLE source_mentions (
    source_id       TEXT NOT NULL,
    data_source_id  TEXT NOT NULL,
    first_seen_at   DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
    last_seen_at    DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY (source_id, data_source_id),
    FOREIGN KEY (source_id) REFERENCES sources(id) ON DELETE CASCADE,
    FOREIGN KEY (data_source_id) REFERENCES data_sources(id) ON DELETE CASCADE
);
CREATE INDEX idx_source_mentions_data_source ON source_mentions(data_source_id);

CREATE TABLE source_domain_routes (
    id                  TEXT PRIMARY KEY,
    evidence_source_id  TEXT NOT NULL,
    domain_id           TEXT NOT NULL,
    data_source_id      TEXT NOT NULL,
    route_origin        TEXT NOT NULL DEFAULT 'POOL',
    score               REAL NOT NULL DEFAULT 0,
    reason_json         TEXT NOT NULL DEFAULT '{}',
    selected            BOOLEAN NOT NULL DEFAULT 0,
    created_at          DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY (evidence_source_id) REFERENCES sources(id) ON DELETE CASCADE,
    FOREIGN KEY (domain_id) REFERENCES seed_domains(id) ON DELETE CASCADE,
    FOREIGN KEY (data_source_id) REFERENCES data_sources(id) ON DELETE CASCADE
);
CREATE INDEX idx_source_routes_domain_created ON source_domain_routes(domain_id, created_at);
CREATE INDEX idx_source_routes_data_source ON source_domain_routes(data_source_id);
CREATE INDEX idx_source_routes_selected ON source_domain_routes(domain_id, selected);

CREATE TABLE source_rejections (
    id              TEXT PRIMARY KEY,
    domain_id       TEXT,
    candidate_id    TEXT,
    source_key      TEXT NOT NULL,               -- source id 或 suggestion_id
    data_source_id  TEXT,
    origin          TEXT NOT NULL DEFAULT 'USER' CHECK (origin IN ('USER', 'WORKFLOW')),
    reason          TEXT,
    created_at      DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
    expires_at      DATETIME,                    -- 仅 WORKFLOW 猜测可过期；USER 永久
    FOREIGN KEY (domain_id) REFERENCES seed_domains(id) ON DELETE CASCADE,
    FOREIGN KEY (candidate_id) REFERENCES candidate_domain_pool(id) ON DELETE CASCADE,
    FOREIGN KEY (data_source_id) REFERENCES data_sources(id) ON DELETE SET NULL
);
CREATE UNIQUE INDEX ux_source_rejections_domain_key
    ON source_rejections(domain_id, source_key) WHERE domain_id IS NOT NULL;
CREATE UNIQUE INDEX ux_source_rejections_candidate_key
    ON source_rejections(candidate_id, source_key) WHERE candidate_id IS NOT NULL;

CREATE TABLE source_domain_stats (
    domain_id             TEXT NOT NULL,
    data_source_id        TEXT NOT NULL,
    routed_count          INTEGER NOT NULL DEFAULT 0,
    processed_count       INTEGER NOT NULL DEFAULT 0,
    done_count            INTEGER NOT NULL DEFAULT 0,
    skipped_count         INTEGER NOT NULL DEFAULT 0,
    briefing_hit_count    INTEGER NOT NULL DEFAULT 0,
    last_briefing_hit_at  DATETIME,
    last_routed_at        DATETIME,
    PRIMARY KEY (domain_id, data_source_id),
    FOREIGN KEY (domain_id) REFERENCES seed_domains(id) ON DELETE CASCADE,
    FOREIGN KEY (data_source_id) REFERENCES data_sources(id) ON DELETE CASCADE
);
CREATE INDEX idx_source_domain_stats_data_source
    ON source_domain_stats(data_source_id);
```

P0 已写入 `source_mentions`；P1 已启用 `source_domain_routes` 的池路由（默认关闭、影子优先）、`source_rejections` 的恢复/重评 API 与双写、`source_domain_stats` 的简报命中计数。旧的 `source_rejections_json` / `user_rejected_source_ids_json` 暂时保留为兼容读取源，P2 移除。WORKFLOW 拒绝默认 60 天过期；USER 拒绝永久保留，恢复后不自动重绑。

#### 提案判断表：`proposal_judgments`

保存领域/知识提案的归一化、联网核验、类型判断与用户覆盖。`pending_item_id` 指向判断通过后创建的候选领域、实体或关系；拒绝/待修正只保留判断记录。`payload_json` 含原始提案与 `co_proposed_entities`，`user_evidence_json` / `web_verification_json` 保存证据与联网结果，`validation_json` 保存确定性校验和结构化输出。

```sql
CREATE TABLE proposal_judgments (
    id                  TEXT PRIMARY KEY,
    proposal_kind       TEXT NOT NULL,                -- DOMAIN / ENTITY / RELATION
    origin              TEXT NOT NULL,                -- CONVERSATION / SCOUT / EXTRACTION
    trust_mode          TEXT NOT NULL,                -- DECLARED / EVIDENCE_GATED
    target_domain_id    TEXT,
    origin_session_id   TEXT,
    normalized_key      TEXT NOT NULL,
    proposed_name       TEXT NOT NULL,
    payload_json        TEXT NOT NULL DEFAULT '{}',
    user_evidence_json  TEXT NOT NULL DEFAULT '{}',
    web_verification_json TEXT NOT NULL DEFAULT '{}',
    status              TEXT NOT NULL DEFAULT 'JUDGING',
    verdict             TEXT,
    reasons_json        TEXT NOT NULL DEFAULT '[]',
    related_domain_id   TEXT,
    related_candidate_id TEXT,
    related_judgment_id TEXT,
    validation_json     TEXT NOT NULL DEFAULT '{}',
    pending_item_id     TEXT,
    judged_at           DATETIME,
    expires_at          DATETIME,
    created_at          DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at          DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE INDEX idx_proposal_judgments_key ON proposal_judgments(proposal_kind, normalized_key);
CREATE INDEX idx_proposal_judgments_status ON proposal_judgments(status);
CREATE INDEX idx_proposal_judgments_pending ON proposal_judgments(pending_item_id);
```

#### 候选知识整合表：`knowledge_integrations`

每条 `PENDING_ADMISSION` 实体/关系对应一行。规划只写预览，`ACCEPTED` 后条目离开候选中心；`preview_json` 保存用户可编辑的有效预览，`generated_preview_json` 保存模型原始结果用于审计。

```sql
CREATE TABLE knowledge_integrations (
    item_id             TEXT PRIMARY KEY,             -- entities.id / relations.id
    item_type           TEXT NOT NULL,                -- ENTITY / RELATION
    domain_id           TEXT NOT NULL,
    judgment_id         TEXT,
    status              TEXT NOT NULL DEFAULT 'NOT_STARTED',
    preview_json        TEXT NOT NULL DEFAULT '{}',
    generated_preview_json TEXT,
    attempts            INTEGER NOT NULL DEFAULT 0,
    error_message       TEXT,
    generated_at        DATETIME,
    created_at          DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at          DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE INDEX idx_knowledge_integrations_status ON knowledge_integrations(status);
CREATE INDEX idx_knowledge_integrations_domain_status ON knowledge_integrations(domain_id, status);
```

#### 候选领域表：`candidate_domain_pool`

记录所有待创建领域的候选卡（领域提案中心）：来源包括用户对话（`CONVERSATION`）与逐篇领域侦察（`SCOUT`）。**先由统一提案管线完成归一化查重、对话来源联网核验与领域判断；判断通过后才创建候选卡。信源方案由信源管理异步生成；是否创建由用户在候选卡确认。** 候选卡可编辑名称、别名、定义、范围、关键词、核心问题、信源绑定与来源证据。判断结论写入 `admission_json` 与关联的 `proposal_judgments`；非 `DOMAIN` 时必须有可展示的原因；名称/定义/范围/关键词/核心问题的实质编辑会触发新的判断并将候选重置为待判断状态。生命周期只有 `status`：`PENDING_CONFIRMATION / PROMOTED / DELETED`；判断子状态由 `proposal_judgments.status` 表达。**忽略即硬删除候选行与来源领域行，不保留墓碑、不做永久抑制；未来新证据可重新进入候选领域。** 忽略候选时同步物理删除所有简报期号（含已归档期号）中 `target_type='CANDIDATE'` 且 `target_id=候选ID` 的条目，并重建受影响期号的摘要、计数与引用索引；晋升出的领域被删除时，对应候选记录及其在其他领域简报中的关联条目一并删除。领域侦察与判断队列受每日新增候选数与全局待处理上限约束；对话候选受用户显式操作与配额约束。存量候选迁移时按旧 `promotion_status` 回填 `status`，随后删除 `curation_status` / `promotion_status` 列；`origin_context_json` 与 `source_need_json` 默认 `{}`。

SQL

```
CREATE TABLE candidate_domain_pool (
    id                          TEXT PRIMARY KEY,
    candidate_name              TEXT NOT NULL,         -- 候选标准名（用户可在创建前编辑）
    normalized_key              TEXT NOT NULL,         -- 归一化检索键
    aliases_json                TEXT NOT NULL DEFAULT '[]', -- 中英文别名、缩写、旧称
    embedding_json              TEXT,                  -- 候选名称单位向量（用于跨表述归并）
    embedding_model             TEXT,                  -- 生成向量的模型标识（provider_id:model_id）
    embedding_dim               INTEGER,               -- 向量维度（校验一致性）

    origins_json                TEXT NOT NULL DEFAULT '[]', -- CONVERSATION / SCOUT（旧数据可能含 LANDSCAPE）
    origin_session_id           TEXT,                  -- 对话来源会话 ID
    origin_context_json         TEXT NOT NULL DEFAULT '{}', -- 对话原始意图/用户原话摘要、duplicate_hints/similarity_override，供领域判断与审计
    status                      TEXT NOT NULL DEFAULT 'PENDING_CONFIRMATION'
                                    CHECK (status IN ('PENDING_CONFIRMATION', 'PROMOTED', 'DELETED')),
    accent_color                TEXT,                  -- 候选卡创建时分配的调色板色值；晋升后复制到 seed_domains
    judgment_id                 TEXT,                  -- 最新一次领域判断记录
    description                 TEXT,                  -- 领域定义（2–4 句）
    scope_includes_json         TEXT NOT NULL DEFAULT '[]',
    scope_excludes_json         TEXT NOT NULL DEFAULT '[]',
    keywords_json               TEXT NOT NULL DEFAULT '[]',
    core_questions_json         TEXT NOT NULL DEFAULT '[]',
    name_basis                  TEXT,                  -- 标准命名依据
    curator_rationale           TEXT,                  -- 准入/命名/章程生成理由
    admission_json              TEXT NOT NULL DEFAULT '{}', -- 准入结论、路由、关联领域/候选
    validation_json             TEXT NOT NULL DEFAULT '{}', -- 命名/查重/字段/信源校验结果

    source_need_json            TEXT NOT NULL DEFAULT '{}', -- 领域判断输出的信源需求（适配器/查询意图，不含 URL）
    source_plan_json            TEXT NOT NULL DEFAULT '{}', -- 已有信源绑定 + 建议新建信源 + 验证状态
    source_plan_status          TEXT NOT NULL DEFAULT 'NOT_REQUESTED'
                                    CHECK (source_plan_status IN ('NOT_REQUESTED', 'PENDING', 'DISCOVERING', 'READY', 'NO_MATCH', 'FAILED', 'STALE')),
    user_rejected_source_ids_json TEXT NOT NULL DEFAULT '[]', -- 用户拒绝的信源管理建议信源，避免反复添加

    cross_domain_scenario       TEXT,                  -- 跨领域归并后的组合/赋能场景描述
    recommendation_level        TEXT NOT NULL DEFAULT 'EXPLORATORY'
                                    CHECK (recommendation_level IN ('HIGH', 'MEDIUM', 'EXPLORATORY')),
    scout_confidence            REAL,                  -- 领域侦察语义判断置信度（0~1，仅作参考）
    scout_rationale             TEXT,                  -- 领域侦察判断理由（必须可读、可审计）
    supporting_source_count     INTEGER NOT NULL DEFAULT 0, -- 支持来源数（仅展示，不参与晋升）
    supporting_source_ids_json  TEXT NOT NULL DEFAULT '[]', -- 已关联证据来源 ID（sources.id），用于去重与证据回看

    promoted_domain_id          TEXT,                  -- 确认创建后生成的正式领域 ID；领域删除时随候选记录一并清除
    duplicate_domain_id         TEXT,                  -- 准入/查重命中的已有领域（展示用）
    duplicate_candidate_id      TEXT,                  -- 命中的已有候选（展示用）
    charter_version             INTEGER NOT NULL DEFAULT 1,
    curated_at                  DATETIME,
    first_seen_at               DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
    last_seen_at                DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
    last_scouted_at             DATETIME,
    FOREIGN KEY (promoted_domain_id) REFERENCES seed_domains(id) ON DELETE CASCADE
);

CREATE UNIQUE INDEX idx_candidate_pool_norm ON candidate_domain_pool(normalized_key);
CREATE INDEX idx_candidate_pool_lifecycle ON candidate_domain_pool(status);
CREATE INDEX idx_candidate_pool_source_plan ON candidate_domain_pool(source_plan_status);
```

领域侦察/领域判断保存候选时使用当前模型缓存候选名称向量；领域表通过 `domain_embeddings` 缓存领域签名向量。查重规则：名称/归一化键/别名命中是确定性硬查重，直接返回既有领域或候选，不新建、不修改；语义相似只写入候选的 `origin_context_json.duplicate_hints`（并返回给对话）作为提示，不自动合并、不改名。对话创建遇到 `SIMILAR_*` 时必须由用户明确 override（`similarity_override_reason`）后才创建。领域侦察完全同键/别名命中时把新证据追加到既有候选；仅语义相似时创建新的 raw candidate 并保留提示。忽略即硬删除，候选去重不记忆已删除项；向量模型未配置或调用失败时退回纯确定性查重。`source_plan_json.items[]` 由信源管理写入，包含 `suggestion_id`（adapter+endpoint 稳定键）、`origin`（`WORKFLOW`/`USER`）、`probe_summary`、`probed_at`、`validation_status` 与 `quality_score`；用户拒绝的 `suggestion_id` 写入 `user_rejected_source_ids_json`，重新发现按该键排除。

#### 候选来源领域表：`candidate_origin_domains`

同一候选可能从多个种子领域的内容中被发现，且不同领域下的跨界场景可能不同；来源领域独立成表，支持按领域检索与审计。对话候选可能没有来源领域，此时本表为空，来源信息保存在 `origins_json` / `origin_session_id`。领域删除时本表行随外键级联删除，但删除前会把领域名称快照写入候选的 `origin_context_json.deleted_origin_domains`；候选卡因此仍可显示“关联：领域名（已删除）”，而后继领域侦察只会使用仍存在的领域，不会基于已删除领域继续推荐。   

SQL

```
CREATE TABLE candidate_origin_domains (
    candidate_id        TEXT NOT NULL,
    domain_id           TEXT NOT NULL,
    scenario            TEXT,                        -- 该来源领域下的跨界场景描述
    first_seen_at       DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
    last_seen_at        DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY (candidate_id, domain_id),
    FOREIGN KEY (candidate_id) REFERENCES candidate_domain_pool(id) ON DELETE CASCADE,
    FOREIGN KEY (domain_id) REFERENCES seed_domains(id) ON DELETE CASCADE
);

CREATE INDEX idx_candidate_origin_domain ON candidate_origin_domains(domain_id);
```

### 4. 参数配置表：`system_configs`

集中存储需要用户调整的治理参数（领域侦察单条内容候选领域上限、信源管理阈值与配额）与系统内部默认配置。**候选领域晋升不设 DF 自动晋升阈值；DF/来源数仅作界面展示与审计。** 治理参数页暴露 `scout.max_candidates_per_item` 与 `source.*` 系列；模型、抽取等其余配置由系统内部管理。   

SQL

```
CREATE TABLE system_configs (
    config_key          TEXT PRIMARY KEY,              -- 参数键名
    config_value        TEXT NOT NULL,                 -- 参数值（建议统一存字符串，按 value_type 解析）
    value_type          TEXT NOT NULL CHECK (value_type IN ('FLOAT', 'INT', 'BOOLEAN', 'JSON', 'STRING')),
    category            TEXT NOT NULL,                 -- 参数分组（CANDIDATE_POOL / SOURCE_MANAGEMENT / MODEL_PROVIDER / EXTRACTION / VECTOR_SEARCH）
    description         TEXT,                        -- 参数业务含义说明
    updated_at          DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP
);

-- 默认初始化种子参数（与 PRD（01）约定保持一致）
INSERT INTO system_configs (config_key, config_value, value_type, category, description) VALUES
    ('scout.max_candidates_per_item',     '3',    'INT',   'CANDIDATE_POOL',     '单条 RawItem 最多产出的候选领域数，防止候选领域刷屏；治理参数页暴露'),
    ('source.zero_relevance_unbind_threshold', '20', 'INT', 'SOURCE_MANAGEMENT', '信源管理绑定信源对本领域连续 SKIPPED 达到该值后可解绑；用户绑定信源只提示'),
    ('source.no_relevant_days',           '90',   'INT',   'SOURCE_MANAGEMENT', '信源管理绑定信源长期无相关命中天数，达到后可解绑；优先找到替代信源再解绑'),
    ('source.min_quality_score',          '0.6',  'FLOAT', 'SOURCE_MANAGEMENT', '信源自动创建/绑定所需的最低质量分（探测+相关性采样；内部维护，不在设置页暴露）'),
    ('source.max_sources_per_domain',     '15',   'INT',   'SOURCE_MANAGEMENT', '每个领域的核心信源上限；超出的长尾由兜底池按需路由'),
    ('source.max_sources_per_category',   '3',    'INT',   'SOURCE_MANAGEMENT', '每个覆盖类别保留的核心信源上限'),
    ('source.cold_start_days',            '45',   'INT',   'SOURCE_MANAGEMENT', '信源绑定后的冷启动保护天数；保护期内不因低产出自动解绑'),
    ('source.news_scan_include_patch',    'false', 'BOOL', 'SOURCE_MANAGEMENT', '简报“最新扫描资讯”是否包含纯 PATCH 版本发布'),
    ('source.max_new_sources_per_day',    '10',   'INT',   'SOURCE_MANAGEMENT', '信源管理每日最多新建信源数'),
    ('source.max_audits_per_day',         '12',   'INT',   'SOURCE_MANAGEMENT', '每日自动信源审计任务上限；0 表示关闭周期审计，手动检查仍可用'),
    ('source.audit_interval_hours',       '24',   'INT',   'SOURCE_MANAGEMENT', '信源健康与领域覆盖度审计周期'),
    ('source.discovery_search_api_enabled', 'false', 'BOOLEAN', 'SOURCE_MANAGEMENT', '是否允许信源发现使用 Tavily/SearXNG；默认关闭，只用于发现 RSS/机构博客页面，不直接信任搜索结果'),
    ('model.startup_default',             'null', 'JSON', 'MODEL_PROVIDER', '全局启动默认模型；须为某已连接供应商中已勾选的可用模型，启动时Atlas默认选中；无可用模型时为 null'),
    ('extraction.background_model',       'null', 'JSON', 'MODEL_PROVIDER', '后台批量抽取/领域扩展任务可选指定模型（如轻量低成本模型）；为 null 时跟随全局可用模型解析规则'),
    ('extraction.sampling_mode',          '"ADAPTIVE"', 'JSON', 'EXTRACTION', '抽取采样模式：ADAPTIVE（高权重领域或首轮存在跨步推理/自定义本体时触发 K=3）或 ALWAYS_K3；系统内部默认配置，不在治理参数页暴露');
```

### 5. 模型供应商、检索工具与本地密钥表（`llm_providers`、`llm_models`、`search_tools`）

支撑 PRD（01）FR-4.2 的多供应商目录、端点、密钥、模型勾选与启动默认模型。供应商的静态元数据（名称、默认端点、是否需要密钥、申请链接、内置模型）由代码注册表维护；下列表仅持久化用户可变状态。

SQL

```
CREATE TABLE llm_providers (
    provider_id          TEXT PRIMARY KEY,             -- deepseek / kimi / minimax / qwen / zai / ollama
    endpoint             TEXT NOT NULL,                -- 用户可编辑的服务端点（修改即自动保存）
    api_key_ciphertext   BLOB,                         -- AES-GCM 密文；禁止明文
    api_key_hint         TEXT,                         -- 仅保留末 4 位用于脱敏展示（如 sk-***abcd）
    key_updated_at       DATETIME,
    connected            BOOLEAN NOT NULL DEFAULT 0,   -- 当前是否可用；复测失败或未连接时置 0
    needs_retest         BOOLEAN NOT NULL DEFAULT 0,   -- 端点修改后置 1；测试成功后清零
    last_test_ok         BOOLEAN,
    last_test_latency_ms INTEGER,
    last_test_message    TEXT,
    last_test_at         DATETIME,
    created_at           DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at           DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE llm_models (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    provider_id     TEXT NOT NULL,
    model_id        TEXT NOT NULL,                     -- 供应商侧模型标识（API 调用使用）
    display_name    TEXT NOT NULL,                     -- 原样保留用户添加的模型名称，不追加厂商后缀
    is_custom       BOOLEAN NOT NULL DEFAULT 0,        -- 内置模型为 0，自定义模型为 1
    model_kind      VARCHAR NOT NULL DEFAULT 'CHAT',   -- CHAT（语言/对话） / EMBEDDING（向量）
    enabled         BOOLEAN NOT NULL DEFAULT 1,        -- 是否启用；勾选的模型必须启用
    is_selected     BOOLEAN NOT NULL DEFAULT 0,        -- 是否勾选；勾选后进入“输入框的模型选择器”
    sort_order      INTEGER NOT NULL DEFAULT 0,
    deleted_at      DATETIME,                          -- 软删除；内置/自定义模型均可删除
    created_at      DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at      DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY (provider_id) REFERENCES llm_providers(provider_id) ON DELETE CASCADE,
    UNIQUE(provider_id, model_id)
);

CREATE INDEX idx_llm_models_provider_active
    ON llm_models(provider_id, deleted_at);
CREATE INDEX idx_llm_models_selected
    ON llm_models(is_selected, deleted_at);
```

关键规则：

- **密钥安全**：`api_key_ciphertext` 由 AES-GCM 加密，主密钥放操作系统凭据管理器；接口与日志只使用 `api_key_hint` 做掩码展示，永不返回明文。密钥保存采用“先测试、通过后加密落库”，失败不写入。
- **模型用途**：`llm_models.model_kind` 区分 `CHAT`（语言/对话与后台推理）与 `EMBEDDING`（向量检索）。供应商、密钥与端点由两类模型共用，向量模型不单独建供应商表或密钥。`EMBEDDING` 只能被 `system_configs.embedding.model` 引用，不能勾选到输入框模型选择器、不参与启动默认回退；`CHAT` 不能保存为向量检索模型。内置向量模型：通义千问 `text-embedding-v4`/`text-embedding-v3`、智谱 `embedding-3`/`embedding-2`、硅基流动 `BAAI/bge-m3`/`BAAI/bge-large-zh-v1.5`/`Qwen/Qwen3-Embedding-0.6B`/`Qwen/Qwen3-Embedding-8B`、Ollama `nomic-embed-text`/`bge-m3`（Ollama 模型需本地已拉取，未拉取时在供应商详情标记不可用，也可通过“获取可用模型”导入其他本地向量模型）。
- **模型勾选**：`llm_models.is_selected` 表示该模型是否出现在“输入框的模型选择器”，仅对 `CHAT` 模型有意义。语言模型由全局启动默认模型统一标识；内置与自定义模型初始均未勾选。用户可在供应商详情中勾选模型，也可在“输入框的模型选择器”列表中取消勾选，两处状态同源同步。只有已连接供应商的已勾选、启用且未删除语言模型才进入选择器；勾选状态允许在供应商未连接时预先保存，连接成功后生效。
- **启动默认模型**：全局启动默认模型存于 `system_configs.model.startup_default`（JSON：`{"provider_id":"deepseek","model_id":"deepseek-chat"}`），其值必须是某个已连接供应商中已勾选的可用模型。Atlas运行期切换模型只影响当前会话，不回写该配置；设置启动默认只在下次启动生效。
- **删除持久化**：内置与自定义模型均通过 `deleted_at` 软删除，删除时同时清除其 `is_selected`；禁用模型同样清除勾选。启动时的注册表补种只插入从未出现过的 `(provider_id, model_id)`，已删除记录不会被恢复。用户重新添加同 ID 模型时复活原行，并保持未勾选。
- **启动默认补位**：启动默认模型被取消勾选、删除、禁用，或其供应商断开时，优先顺延到同一已连接供应商的下一个已勾选模型；若该供应商没有其他已勾选模型，则回退到注册表顺序中最前的可用已勾选模型。若没有任何可用模型，启动默认为空，选择器显示未配置状态并阻止发送。
- **状态语义**：`connected=1` 表示当前可用；端点修改后置 `needs_retest=1`（界面显示“待复测”），测试成功后清零并置 `connected=1`；复测失败则清零 `needs_retest` 并置 `connected=0`、`last_test_ok=0`（界面显示“连接失败”）。保存密钥后仍允许复测。
- **状态派生顺序**：需密钥但未保存密钥 → `未设置`；`needs_retest=1` → `待复测`；`last_test_ok=false` → `连接失败`；`connected=1` → `已连接`；无需密钥且未测试（Ollama）→ `无需密钥`。该规则对无需密钥的供应商同样生效，避免 Ollama 复测失败时回到“无需密钥”而掩盖故障。
- **启动默认修复**：应用启动时，以及勾选/取消勾选、删除/禁用模型、移除密钥、连接测试状态变化等相关写操作后，统一重算有效启动默认模型并落库；若没有可用模型则写空值。`GET /providers` 只读取有效值，不产生写副作用。
- **旧库迁移**：来自早期版本的本地数据库在启动时会自动新增 `is_selected` 列，将原 `is_default=1` 且未删除的模型转换为已勾选，随后删除旧的供应商默认唯一索引与不再使用的 `is_default` 列；新库直接按上述 Schema 创建。

#### 检索与核验工具配置表：`search_tools`

Tavily 等搜索 API **不属于采集信源**，独立存储其供应商、端点、加密密钥与连接状态，供 `web_search` 能力使用；其返回的权威网页在事实核查通过后可落成 `sources(WEB_PAGE)` 进入证据链。   

SQL

```
CREATE TABLE search_tools (
    id                  TEXT PRIMARY KEY,
    name                TEXT NOT NULL,                 -- 工具名称，如 "Tavily"
    provider_type       TEXT NOT NULL CHECK (
                            provider_type IN ('TAVILY', 'SEARXNG', 'ARXIV_API', 'CUSTOM')
                        ),
    endpoint            TEXT NOT NULL,
    api_key_ciphertext  BLOB,                          -- 本机 AES-GCM 密文；禁止明文
    api_key_hint        TEXT,                          -- 掩码展示，如 "tvly-••••3f2a"
    status              TEXT NOT NULL DEFAULT 'UNTESTED'
                            CHECK (status IN ('CONNECTED', 'UNTESTED', 'ERROR', 'DISABLED')),
    last_test_at        DATETIME,
    last_latency_ms     INTEGER,
    last_error          TEXT,
    created_at          DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at          DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE UNIQUE INDEX idx_search_tools_provider ON search_tools(provider_type, endpoint);
```

关键规则：与 LLM 供应商密钥一致，采用“先测试、通过后加密落库”，失败不写入；接口与日志只返回 `api_key_hint` 掩码。搜索工具不参与 `data_sources` 调度，也不出现在“数据信源通道”列表。

当前实现状态：`TAVILY` / `SEARXNG` 已接入真实检索；`status` 由连接测试驱动（`CONNECTED` / `ERROR`），`UNTESTED` 表示端点变更或待测试，`DISABLED` 表示用户停用且即使测试成功也不参与检索。`web_search` 与知识提案联网核验只读取最新 `CONNECTED` 工具；密钥按 `search-tool:{id}` 的 AAD 绑定加密，不能跨工具复用密文。   

### 6. Atlas 对话会话与能力动作表（`atlas_sessions`、`atlas_actions`、`atlas_messages`）

支撑 PRD（01）FR-2.2 的多会话管理：新建会话、历史会话列表、点击恢复上下文继续对话、删除单条会话记录。会话、消息与能力动作由后端持久化，是 Atlas 面板历史内容的唯一权威来源；前端 localStorage 仅保留对话面板位置/尺寸、会话栏折叠状态与悬浮球首次引导提示标记等纯 UI 状态。悬浮球坐标不再持久化，每次启动复位到侧边栏右侧固定初始位。

#### 会话表：`atlas_sessions`

SQL

```
CREATE TABLE atlas_sessions (
    id                  TEXT PRIMARY KEY,              -- 会话 ID（如 sess_xxxx）
    title               TEXT NOT NULL,                 -- 历史会话标题，默认取首条用户消息截断（超过 22 字加“…”）
    created_at          DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at          DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP  -- 最后一条消息写入时间，历史列表按此倒序
);

CREATE INDEX idx_atlas_sessions_recent ON atlas_sessions(updated_at DESC);
```

#### 能力动作表：`atlas_actions`

记录用户可见的待确认动作与执行状态。`PROPOSE` 能力只创建 action 与审计记录，不直接写图谱；`WRITE_CONFIRM` 能力由用户在 action 卡片上确认后，通过 `/api/v1/atlas/actions/{action_id}/execute` 确定性执行。

SQL

```
CREATE TABLE atlas_actions (
    id                   TEXT PRIMARY KEY,              -- 动作 ID（如 act_xxxx）
    session_id           TEXT NOT NULL,
    action_type          TEXT NOT NULL,                -- 当前新 Action 仅 DOMAIN_ENRICHMENT；GRAPH_EDIT / INTEL_SUBMISSION / DOMAIN_REVISION 等仅历史排空或审计展示；领域/知识提案不生成 Action
    status               TEXT NOT NULL DEFAULT 'AWAITING_CONFIRMATION'
                             CHECK (status IN ('AWAITING_CONFIRMATION', 'RUNNING', 'COMPLETED', 'FAILED', 'CANCELLED')),
    input_json           TEXT NOT NULL,                -- 能力调用入参快照
    result_json          TEXT,                         -- 结构化结果（如 DialogueGateOutput）
    fact_check_record_id TEXT,                         -- 历史 INTEL_SUBMISSION 关联的审计记录
    error_message        TEXT,
    created_at           DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at           DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY (session_id) REFERENCES atlas_sessions(id) ON DELETE CASCADE,
    FOREIGN KEY (fact_check_record_id) REFERENCES fact_check_records(id) ON DELETE SET NULL
);

CREATE INDEX idx_atlas_actions_session ON atlas_actions(session_id, id);
CREATE INDEX idx_atlas_actions_status ON atlas_actions(status);
```

> `action_type` 不设 CHECK 约束，由运行时 `CapabilityRegistry` 校验；新增能力类型无需重建 SQLite 表。

#### 消息表：`atlas_messages`

SQL

```
CREATE TABLE atlas_messages (
    id                   INTEGER PRIMARY KEY AUTOINCREMENT, -- 自增保证会话内稳定顺序
    session_id           TEXT NOT NULL,
    role                 TEXT NOT NULL CHECK (role IN ('user', 'assistant')),
    content              TEXT NOT NULL,                -- 面向用户的最终文本；ACTION 消息为卡片摘要
    kind                 TEXT NOT NULL DEFAULT 'CHAT'
                             CHECK (kind IN ('CHAT', 'ACTION')), -- 普通对话或能力动作卡片
    action_id            TEXT,                         -- kind='ACTION' 时关联 atlas_actions.id
    provider_id          TEXT,                         -- ASSISTANT 消息：实际使用的供应商 ID
    model_id             TEXT,                         -- ASSISTANT 消息：实际使用的模型 ID
    model_display_name   TEXT,                         -- ASSISTANT 消息：模型展示名快照（模型删除后仍可显示）
    metadata_json        TEXT NOT NULL DEFAULT '{}',   -- 扩展字段（引用、渲染提示等）
    created_at           DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY (session_id) REFERENCES atlas_sessions(id) ON DELETE CASCADE,
    FOREIGN KEY (action_id) REFERENCES atlas_actions(id) ON DELETE SET NULL
);

CREATE INDEX idx_atlas_messages_session ON atlas_messages(session_id, id);
```

关键规则：

- **懒创建会话**：点击“新建会话”只清空前端当前会话状态，不写库；首次调用 `/api/v1/atlas/chat` 且未携带 `session_id` 时，后端在写入首条用户消息的同一事务中创建 `atlas_sessions`，因此空会话不会进入历史列表。标题取首条用户消息（去除首尾空白，超过 22 字截断并追加“…”）；每次写入消息或更新 action 状态同步刷新 `updated_at`，历史列表按此倒序。
- **只持久化可见终稿**：用户消息在请求受理时落库；助手消息仅在最终回答成功产出后落库；能力动作以 `kind='ACTION'` 的助手消息落库，`content` 为卡片摘要，完整结构化结果存放在 `atlas_actions.result_json`。system prompt、流式增量与 tool 消息均为运行时状态，不落库；中断/失败时保留用户消息、不写助手消息，恢复历史时不会出现半截回答。失败但已写入用户消息的会话仍会进入历史列表（用户可重新提问）。
- **能力动作生命周期**：`PROPOSE` 能力创建 `atlas_actions` 行（默认 `AWAITING_CONFIRMATION`）并返回 `action_id`；模型最终回答与 `kind='ACTION'` 消息引用该 action。用户在前端 action 卡片上确认后调用 `/api/v1/atlas/actions/{action_id}/execute`，由确定性能力执行；`SKIP` 置 `CANCELLED`，确认入库置 `RUNNING → COMPLETED`（异步抽取状态可写入 `result_json`）。模型不得直接写图谱，也不得在 action 未完成时声称已入库。
- **模型快照**：助手消息记录当时的 `provider_id` / `model_id` / `model_display_name`，供历史会话追溯实际使用的模型（界面不展示模型名称）；这些字段不设外键，避免供应商或模型删除后历史消息失效。
- **上下文恢复**：`/atlas/chat` 按 `session_id` 读取最近 20 条 / 32KB 的 `CHAT` 消息（按 `id` 升序、user/assistant 成对截断，不含本次问题；含失败轮次遗留的用户消息），并附加最近 action 摘要（`action_type`、`status`、结果摘要）；`ACTION` 卡片正文不直接作为 assistant 消息注入，避免模型把系统卡片当成自己的发言。`GET /api/v1/atlas/sessions/{session_id}` 返回完整消息与 action 卡片供前端渲染。
- **提案工具**：`propose_domain` / `propose_knowledge` 只创建判断记录与候选，不创建 Action；`propose_domain_enrichment` 仍生成 `DOMAIN_ENRICHMENT` 确认卡。历史 `INTEL_SUBMISSION` / `GRAPH_EDIT` Action 仅保留读取与排空，不再创建新记录。
- **删除（彻底清除）**：`DELETE /api/v1/atlas/sessions/{session_id}` 执行硬删除。`atlas_actions`、`atlas_messages` 与 `fact_check_records` 均通过 `session_id` 外键 `ON DELETE CASCADE` 随会话一并删除（含待确认 action 与待裁决校验记录）；重复删除按幂等成功处理，删除后列表与详情均不可见。
- **删除边界**：已通过用户裁决入库的 `sources(USER_DIALOGUE)`（含 `sources.raw_excerpt` 原文片段与 `evidence_links` 引用）以及图谱节点/连边**不随会话删除回滚**——它们已从聊天历史转化为知识资产，删除会破坏溯源链；若需清除已入库内容，应另行提供图谱/信源删除能力，不在会话删除范围内。

### 7. 简报与跨模块长任务表（`briefings`、`briefing_entries`、`background_jobs`）

领域判断、知识判断、候选知识整合、领域画像补齐、信源发现/审计、领域补全与领域按需采集（对应 FR-1.1 / FR-1.4 / FR-2.1 / FR-3.3）不属于链 A 的常规抓取/抽取任务，也不新增独立任务系统：`background_jobs` 只作为一张薄任务表记录跨模块长任务的进度与结果；简报不再使用后台 Job 整期生成，而是由事件驱动写入 `briefing_entries`，期号与摘要保存在 `briefings`，当日 `LIVE`、过本地日冻结为 `CLOSED`。相关业务流程与条目生命周期见《08 业务流程全景与功能部件协作说明》。

#### 跨模块长任务表：`background_jobs`

SQL

```sql
CREATE TABLE background_jobs (
    id                  TEXT PRIMARY KEY,
    job_type            TEXT NOT NULL CHECK (
                            job_type IN (
                                'DOMAIN_PROFILE', 'DOMAIN_ENRICHMENT',
                                'DOMAIN_REFRESH', 'SOURCE_DISCOVERY',
                                'SOURCE_AUDIT', 'GRAPH_BRIDGE',
                                'PROPOSAL_JUDGMENT', 'KNOWLEDGE_INTEGRATION',
                                'DOMAIN_CURATION', 'BRIEFING_GENERATION' -- 最后两项为历史兼容
                            )
                        ),
    status              TEXT NOT NULL DEFAULT 'PENDING'
                            CHECK (status IN ('PENDING', 'RUNNING', 'COMPLETED', 'FAILED', 'CANCELLED')),
    action_id           TEXT,                        -- DOMAIN_ENRICHMENT 关联的 atlas_actions.id；其他任务可为空
    domain_id           TEXT,                        -- 目标领域；候选阶段可为空
    candidate_id        TEXT,                        -- SOURCE_DISCOVERY / 历史 DOMAIN_CURATION 的目标候选卡
    pending_item_id     TEXT,                        -- PROPOSAL_JUDGMENT / KNOWLEDGE_INTEGRATION 的候选知识/领域条目
    trigger_source      TEXT NOT NULL DEFAULT 'MANUAL'
                            CHECK (trigger_source IN ('SCHEDULER', 'MANUAL', 'EVENT')), -- 系统/定时器/用户/事件触发
    input_json          TEXT NOT NULL DEFAULT '{}',  -- 任务输入快照（领域意图、目标数量、日期范围、用户指令等）
    progress_json       TEXT NOT NULL DEFAULT '{}',  -- 阶段/进度（ADMISSION/NAMING/CHARTER/SOURCE_REQUESTED 等）
    result_json         TEXT,                        -- 候选卡结果、信源方案、审计结果、简报 ID/跳过原因等
    error_message       TEXT,
    created_at          DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
    started_at          DATETIME,
    finished_at         DATETIME,
    FOREIGN KEY (action_id) REFERENCES atlas_actions(id) ON DELETE SET NULL,
    FOREIGN KEY (domain_id) REFERENCES seed_domains(id) ON DELETE SET NULL,
    FOREIGN KEY (candidate_id) REFERENCES candidate_domain_pool(id) ON DELETE CASCADE
);

CREATE UNIQUE INDEX idx_background_jobs_action
    ON background_jobs(action_id)
    WHERE action_id IS NOT NULL;
CREATE INDEX idx_background_jobs_status ON background_jobs(status, created_at);
CREATE INDEX idx_background_jobs_domain ON background_jobs(domain_id, job_type, created_at);
CREATE INDEX idx_background_jobs_candidate ON background_jobs(candidate_id, job_type, created_at);
-- 历史兼容：不再创建 BRIEFING_GENERATION 任务，索引保留用于旧数据
CREATE UNIQUE INDEX idx_background_jobs_active_briefing
    ON background_jobs(domain_id)
    WHERE job_type = 'BRIEFING_GENERATION' AND status IN ('PENDING', 'RUNNING');
CREATE UNIQUE INDEX idx_background_jobs_active_refresh
    ON background_jobs(domain_id)
    WHERE job_type = 'DOMAIN_REFRESH' AND status IN ('PENDING', 'RUNNING');
CREATE UNIQUE INDEX idx_background_jobs_active_proposal_judgment
    ON background_jobs(candidate_id)
    WHERE job_type = 'PROPOSAL_JUDGMENT' AND candidate_id IS NOT NULL AND status IN ('PENDING', 'RUNNING');
CREATE UNIQUE INDEX idx_background_jobs_active_integration
    ON background_jobs(pending_item_id)
    WHERE job_type = 'KNOWLEDGE_INTEGRATION' AND pending_item_id IS NOT NULL AND status IN ('PENDING', 'RUNNING');
```

关键规则：

- `PROPOSAL_JUDGMENT` 承载同步等待超时的领域/知识判断，以及候选实质编辑后的重新判断；`pending_item_id` 或 `candidate_id` 标识目标。完成后由系统事件通知来源会话。
- `KNOWLEDGE_INTEGRATION` 在候选知识创建/实质编辑后入队，只生成整合预览，不写图谱；同一 `pending_item_id` 最多一个活动任务。用户确认由 `KnowledgeIntegrationWriter` 在请求事务中执行。
- 历史 `DOMAIN_CURATION` 已删除调度与写入路径，启动时会取消遗留 PENDING/RUNNING 任务；仅保留旧 Job 读取。
- `SOURCE_DISCOVERY` 由候选卡创建/章程变更、领域 `onboarding_status=PENDING_SOURCES`、领域“请求信源检查”或信源管理审计触发；LLM 只生成查询计划，确定性代码探测/评分后输出 `source_plan_json` 到候选卡或直接绑定到领域。`SOURCE_AUDIT` 周期性巡检领域覆盖度与信源健康，执行自动绑定/解绑/暂停/退役，并写 `source_binding_events`。两者都不创建/删除领域、不改 `is_active`。每候选/领域最多一个活动 `SOURCE_DISCOVERY`，每领域最多一个活动 `SOURCE_AUDIT`。
- `DOMAIN_ENRICHMENT` 由用户确认 `DOMAIN_ENRICHMENT` action 后创建，`action_id` 唯一约束保证重复确认幂等；Job 只由后台 worker 执行，不向 Atlas 暴露工具。
- `DOMAIN_PROFILE` 仅保留给启动时存量领域画像一次性补齐；新领域由候选卡章程直接落库，不再默认创建该 Job；已移除手动重新生成入口。
- `DOMAIN_REFRESH` 由领域卡片“采集并分析”人工创建，无关联 Action；同一领域同时最多一个 `PENDING`/`RUNNING` 任务，重复点击幂等返回现有任务。Job 依次执行抓取（`ingestion_jobs`）、重试历史失败处理行、消费有界分析预算；结果只写 `PENDING_ADMISSION` 候选，不直接写图谱。取消后执行器在下一阶段检查前退出。
- `GRAPH_BRIDGE` 由候选知识接受后确定性入队，无关联 Action；同一领域存在活动任务时，新实体追加到该任务输入。Job 只调用图谱补全(BRIDGE)，写入 `is_inferred=1` 桥梁节点/边与 `inference_rationale`，不生成 `evidence_links`，失败保持孤岛。
- `BRIEFING_GENERATION` 已废弃：不再创建新任务。历史上由每日定时器或简报页手动生成创建的 Job 仅保留读取与审计展示；简报改为事件驱动写入 `briefing_entries`，每日调度只负责把 `LIVE` 期号冻结为 `CLOSED`，不创建 Job。
- `progress_json` 供 Action/任务卡片展示“生成中 / 校验中 / 写入中 / 完成”；`result_json` 记录领域补全的“新增 / 重复 / 冲突 / 失败”等结果（历史简报 Job 的 `briefing_id` / 跳过原因仍可读取）。
- 失败可重试或取消，取消置 `CANCELLED`；长任务状态不写回 `ingestion_jobs` / `source_domain_processing`，不新增第二套任务账本。

当前实现状态：`background_jobs` 已建表；已实现 `DOMAIN_PROFILE`（仅存量一次性补齐）、`DOMAIN_ENRICHMENT`、`DOMAIN_REFRESH`、`SOURCE_DISCOVERY`、`SOURCE_AUDIT`、`GRAPH_BRIDGE`、`PROPOSAL_JUDGMENT` 与 `KNOWLEDGE_INTEGRATION`；`DOMAIN_CURATION` / `BRIEFING_GENERATION` 仅为历史兼容保留。所有 Job 复用 `GET /background-jobs/{id}`、`retry`、`cancel`；应用启动会把遗留 `RUNNING` Job 恢复为 `PENDING`，并取消已退役的策展/投喂工作。

#### 执行单元运行表：`execution_runs`

用于运行观测的薄记录表，只存执行元数据，不存 Prompt、工具参数、模型输出或用户内容。Atlas 与后台工作流/子流程、模型任务共用此表；`unit_type` 区分 `AGENT / WORKFLOW / MODEL_TASK / MODEL_SERVICE`，`parent_run_id` 标记嵌套运行（如事实核查属于 Atlas 子流程）。

```sql
CREATE TABLE execution_runs (
    id                  TEXT PRIMARY KEY,
    unit_key            TEXT NOT NULL,                 -- atlas / knowledge_extraction / domain_name_review ...
    unit_type           TEXT NOT NULL
                            CHECK (unit_type IN ('AGENT', 'WORKFLOW', 'MODEL_TASK', 'MODEL_SERVICE')),
    display_name        TEXT NOT NULL,
    trigger_source      TEXT NOT NULL DEFAULT 'EVENT',
    status              TEXT NOT NULL DEFAULT 'RUNNING'
                            CHECK (status IN ('RUNNING', 'SUCCEEDED', 'DEGRADED', 'FAILED', 'CANCELLED')),
    parent_run_id       TEXT,                          -- 嵌套运行的父运行
    run_ref_type        TEXT,                          -- JOB / PROCESSING_ROW / SESSION / DOMAIN ...
    run_ref_id          TEXT,
    started_at          DATETIME NOT NULL,
    finished_at         DATETIME,
    duration_ms         INTEGER,                       -- 墙钟耗时
    model_duration_ms   INTEGER NOT NULL DEFAULT 0,    -- 模型调用耗时合计
    prompt_tokens       INTEGER,
    completion_tokens   INTEGER,
    total_tokens        INTEGER,
    llm_calls           INTEGER NOT NULL DEFAULT 0,
    usage_missing       BOOLEAN NOT NULL DEFAULT 0,
    provider_id         TEXT,
    model_id            TEXT,
    error_message       TEXT,                          -- 截断脱敏错误
    created_at          DATETIME NOT NULL
);

CREATE INDEX idx_execution_runs_unit_started ON execution_runs(unit_key, started_at);
CREATE INDEX idx_execution_runs_started ON execution_runs(started_at);
CREATE INDEX idx_execution_runs_status_started ON execution_runs(status, started_at);
CREATE INDEX idx_execution_runs_parent ON execution_runs(parent_run_id);
```

关键规则：

- 写入走独立后台队列，避免与业务事务争抢 SQLite 写锁；Telemetry 失败不影响业务结果。
- 运行结束写入状态、`finished_at`、`duration_ms`、Token 与脱敏错误；`USAGE_MISSING` 标记供应商未回传用量。
- 启动时把遗留 `RUNNING` 标记为 `FAILED`（“进程重启，运行中断”）。
- 默认留存 90 天，由 `RetentionService` 清理；Embedding 等模型服务不逐调用写入，避免噪声。
- 运行观测 API 只返回聚合与最近 5 条异常，不返回 Prompt 或模型输出。

#### 简报期号表：`briefings`

```sql
CREATE TABLE briefings (
    id                        TEXT PRIMARY KEY,
    domain_id                 TEXT NOT NULL,
    briefing_date             DATE NOT NULL,          -- briefing_timezone 本地日；每领域每日一期
    period_start              DATETIME NOT NULL,      -- 本地 00:00 对应 UTC
    period_end                DATETIME NOT NULL,      -- LIVE: 最近追加时间；CLOSED: 次日本地 00:00 UTC
    status                    TEXT NOT NULL DEFAULT 'LIVE'
                                  CHECK (status IN ('LIVE', 'CLOSED')),
    title                     TEXT NOT NULL,
    digest_json               TEXT NOT NULL DEFAULT '[]',  -- 确定性摘要，最多 5 条
    digest_updated_at         DATETIME,
    citation_index_json       TEXT NOT NULL DEFAULT '{}',
    meta_json                 TEXT NOT NULL DEFAULT '{}',
    optional_commentary_json  TEXT,                   -- 预留；当前不生成
    content_json              TEXT NOT NULL DEFAULT '{}', -- 迁移前旧快照兼容；新期号写 '{}'
    generated_by_model        TEXT,
    trigger_source            TEXT NOT NULL DEFAULT 'SCHEDULER'
                                  CHECK (trigger_source IN ('SCHEDULER', 'MANUAL')), -- 历史字段，不再写入
    opened_by                 TEXT NOT NULL DEFAULT 'EVENT'
                                  CHECK (opened_by IN ('SCHEDULER', 'MANUAL', 'EVENT')),
    opened_at                 DATETIME,
    closed_at                 DATETIME,
    created_at                DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at                DATETIME,
    UNIQUE (domain_id, briefing_date),
    FOREIGN KEY (domain_id) REFERENCES seed_domains(id) ON DELETE CASCADE
);

CREATE INDEX idx_briefings_domain_date ON briefings(domain_id, briefing_date DESC);
```

#### 简报条目表：`briefing_entries`

```sql
CREATE TABLE briefing_entries (
    id                  TEXT PRIMARY KEY,
    briefing_id         TEXT NOT NULL,
    seq                 INTEGER NOT NULL,             -- 期号内单调递增
    kind                TEXT NOT NULL CHECK (kind IN (
                            'NEWS', 'VERIFIED_FACT', 'CANDIDATE', 'PENDING',
                            'AI_INFERRED', 'SYSTEM')),
    factuality          TEXT NOT NULL CHECK (factuality IN (
                            'UNVERIFIED', 'VERIFIED', 'CANDIDATE', 'PENDING',
                            'AI_INFERRED', 'SYSTEM')),
    title               TEXT,
    text                TEXT NOT NULL,                -- ≤800 字符
    citation            TEXT,                         -- source:/entity:/relation:/job: 等主引用
    target_type         TEXT CHECK (target_type IN (
                            'SOURCE', 'ENTITY', 'RELATION', 'CANDIDATE',
                            'JOB', 'SOURCE_EVENT', 'OTHER')),
    target_id           TEXT,
    occurred_at         DATETIME NOT NULL,            -- 业务发生时间
    created_at          DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
    generated_by_model  TEXT,                         -- 模板条目为空
    dedupe_key          TEXT NOT NULL,                -- 幂等键；期号内唯一
    status              TEXT NOT NULL DEFAULT 'ACTIVE'
                            CHECK (status IN ('ACTIVE', 'SUPERSEDED', 'DISMISSED')),
    superseded_by_id    TEXT,
    payload_json        TEXT NOT NULL DEFAULT '{}',
    event_key           TEXT,                        -- 多源共振的确定性归并键（P1 起写入）
    resonance_count     INTEGER NOT NULL DEFAULT 0,  -- 独立 data_source 数
    resonance_level     TEXT NOT NULL DEFAULT 'NORMAL'
                            CHECK (resonance_level IN ('NORMAL', 'WATCH', 'CORE')),
    UNIQUE (briefing_id, dedupe_key),
    UNIQUE (briefing_id, seq),
    FOREIGN KEY (briefing_id) REFERENCES briefings(id) ON DELETE CASCADE,
    FOREIGN KEY (superseded_by_id) REFERENCES briefing_entries(id) ON DELETE SET NULL
);

CREATE INDEX idx_briefing_entries_feed
    ON briefing_entries(briefing_id, seq);
CREATE INDEX idx_briefing_entries_kind
    ON briefing_entries(briefing_id, kind, seq);
CREATE INDEX idx_briefing_entries_target
    ON briefing_entries(target_type, target_id);
CREATE INDEX idx_briefing_entries_event_key
    ON briefing_entries(briefing_id, event_key);
```

关键规则：

- **期号懒创建**：第一条条目写入时创建 `briefings` 行；空窗期（无资讯、无知识变化、无信源/任务变化）不建刊、不生成空简报。仅有系统类条目（`PENDING` / `SYSTEM` / `AI_INFERRED`）时仍写入条目供运行观测·内容变更读取，但该期号不出现在科技风向列表。候选晋升与待确认 Action 不进入简报。
- **当日直播、过日冻结**：`status='LIVE'` 接受条目追加，`period_end` / `updated_at` 随追加更新；本地日结束 + `briefing_close_grace_min`（默认 5 分钟）后置 `CLOSED`，冻结 `period_end` / `closed_at` / `digest_json`。收盘为确定性数据库更新，不创建 `background_jobs` 任务。
- **条目不可编辑**：`text` / `citation` / `occurred_at` 写入后不可修改；修正通过追加新条目与生命周期字段体现：`PENDING` 被确认后旧条目置 `SUPERSEDED` 并写 `superseded_by_id`；`NEWS` 被抽取判定与领域无关后置 `DISMISSED`。板块只渲染 `ACTIVE` 条目。
- **事实边界**：`NEWS` 为 `UNVERIFIED`，不得计入已验证事实与证据统计；`core_progress` 只接受 `VERIFIED_FACT`；`PENDING` 不得写成已验证事实；`AI_INFERRED` 必须在文案中明确标注“推断”。
- **摘要**：`digest_json` 由 `ACTIVE` 且属于 `TECH_KINDS` 的条目确定性排序生成（`VERIFIED_FACT` > `CANDIDATE` > `NEWS`，同级取最新），最多 5 条，不额外调用模型。
- **幂等**：写入使用 `(briefing_id, dedupe_key)` 唯一冲突忽略；启动时与每 5 分钟对账一次，补写进程崩溃或部署前遗漏的条目。
- **迟到条目**：归属日已 `CLOSED` 时追加到当前 `LIVE` 期号，`payload.late_arrival=true`，保留原 `occurred_at`；历史期号不改写。
- **多源共振**：`NEWS` 写入时按 `external_id → canonical URL → 标题哈希` 生成 `event_key`，同键条目归组；无 URL/ID 的标题在 72 小时内做 token Jaccard（≥0.6）并查集合并。共振数取 `source_mentions` 中的独立 `data_source_id` 并集（加 payload 渠道），≥2 为 `WATCH`，≥3 为 `CORE`；`OFFICIAL` 与 `COMMUNITY` 同时出现时 2 源即可 `CORE`。只标注，不合并、不删除、不改变 `dedupe_key`；`source_resonance_enabled=false` 时保持默认值。
- **删除**：支持按 `briefing_id` 整期硬删除并级联条目；删除 `LIVE` 后同日后续条目会重新开刊，删除 `CLOSED` 不可恢复。
- **时区**：`briefing_date` 与 `period_start/period_end` 按 `briefing_timezone`（默认 `Asia/Shanghai`）计算；历史期号保留原日期与周期。
- **历史兼容**：迁移前生成的 `content_json` 原样保留；迁移脚本把 digest、citation_index、meta 与 optional_commentary 回填到新字段，并把各板块条目按原板块映射为真实 `kind`（`payload.legacy=true`；`automation_changes` 按引用前缀映射为 `SYSTEM` 或 `PENDING`），回填幂等。
- `简报生成` 只读取业务表投影，不读聊天记录；Atlas 只读最近一期（含当日 `LIVE`）摘要用于播报与追问，不读取完整条目流。
- `citation_index_json` 的 URL 仅来自本地 `sources` 且必须是 http(s)。
- 详细生命周期、触发点与过滤见《08 业务流程全景与功能部件协作说明》；API 见《06 后端架构与API接口契约》。

## 三、 核心字段与业务规则映射速查

| **维度/字段**                           | **归属表**                                   | **业务约束与防幻觉要点** |
| --------------------------------------- | -------------------------------------------- | ------------------------------------------------------------ |
| `normalized_name` / 唯一边索引          | `entities`, `relations`                      | 同领域跨信源按归一化键做 Upsert 合并，复用既有节点/连边并追加 `evidence_links`，避免重复建点。 |
| `is_custom` / `custom_label`            | `entities`, `relations`                      | 无法精准匹配核心本体时置 `is_custom=1`，严禁强行归类，必须填入 `custom_label`；类型编码由 `backend/app/ontology.py` 运行时校验核心类型与 `CUSTOM_*`。 |
| `is_inferred`                           | `entities`, `relations`                      | 孤岛补全或领域级补全生成的节点/边置 `1`，须附带 `inference_rationale`，前端以虚线/差异样式与事实隔离。 |
| `confidence_score`                      | `entities`, `relations`                      | 由自洽性、证据锚定度、本体清晰度多维校准得到 $C \in [0, 1]$，仅作审计/溯源展示参考，不参与固定阈值路由。 |
| `status`                                | `entities`, `relations`                      | `VERIFIED` = 通过证据校验与 模型判断并经用户确认后写入；`PENDING_ADMISSION` = 等待用户确认的知识候选，不进入画布/核心进展/统计，但可在“运行观测 · 内容变更”只读视图中以“待确认”标注出现；`REJECTED` = 后续判定失效的历史记录；抽取阶段被拒绝的条目不写入图谱，不设固定置信度阈值。 |
| `supporting_source_count` / `supporting_source_ids_json` | `candidate_domain_pool` | 支持来源数与证据来源 ID（`sources.id`）集合，仅用于界面展示、审计与去重；**不参与候选领域创建/晋升判定**。候选由领域侦察/对话判断通过后写入，用户确认创建。 |
| `status` / `source_plan_status` | `candidate_domain_pool` | `PENDING_CONFIRMATION → PROMOTED`；判断子状态由 `proposal_judgments.status` 表达；信源方案独立为 `NOT_REQUESTED / PENDING / DISCOVERING / READY / NO_MATCH / FAILED / STALE`。忽略即硬删除，不保留墓碑。 |
| `source_need_json` / `origin_context_json` | `candidate_domain_pool` | 领域判断输出的信源需求（适配器/查询意图，不含 URL）与对话原始意图/上下文；供信源管理与审计使用。 |
| `aliases_json` / `scope_includes_json` / `scope_excludes_json` / `creation_source` / `charter_version` / `onboarding_status` | `seed_domains` | 领域标准名与别名、包含/排除范围、创建来源、章程版本与信源 onboarding 状态；`is_active` 仍为人工生命周期，二者不得混用。 |
| `created_by` / `auto_managed` / `validation_status` / `quality_score` | `data_sources` | 信源创建来源、自动管理标记、探测/相关性校验状态与质量分；信源管理受控自动管理，全局删除仍人工。 |
| `bound_by` / `auto_managed` / `last_relevant_at` / `zero_relevance_streak` / `coverage_status` | `domain_sources` | 信源绑定来源与覆盖指标；信源管理绑定信源可按阈值自动解绑，用户绑定信源只提示不自动解绑；解绑写 `source_binding_events`。 |
| `source_rejections_json` | `seed_domains` | 候选拒绝与用户手动解绑的信源键集合；领域发现/审计跳过这些信源，用户重新绑定时移除。 |
| `source_binding_events.action` / `actor` / `reason` | `source_binding_events` | 信源绑定/解绑/创建/暂停/退役/恢复审计；actor 区分 USER/WORKFLOW/SYSTEM，reason 必须可读；解绑删除 `domain_sources` 行但保留事件；撤销信源管理操作写新的 USER 事件，`PAUSE`/`RETIRE` 的撤销写 `RESUME`。 |
| `source_domain_processing.status` | `source_domain_processing` | `PENDING → RUNNING → DONE / SKIPPED / FAILED`；按 `(evidence_source_id, domain_id)` 去重，失败最多重试 3 次；处理账本默认永久保留（含 `SKIPPED`），随领域删除或后续显式信源删除流程级联清理；哈希变化时重置当前信源绑定领域为 `PENDING`。信源管理以 `DONE` / `SKIPPED` 结果计算 `domain_sources` 的相关命中与低效解绑指标。 |
| `ingestion_jobs.status` | `ingestion_jobs` | `PENDING → RUNNING → COMPLETED / FAILED / CANCELLED`；同源活跃任务唯一；启动时将遗留 `RUNNING` 重置为 `PENDING`。 |
| `model_kind` | `llm_models` | `CHAT`（语言/对话与后台推理）或 `EMBEDDING`（向量检索）；向量模型只能被向量检索配置引用，不能勾选到输入框模型选择器；两类模型共用供应商密钥与端点。 |
| `is_selected` | `llm_models` | 仅 `CHAT` 模型可勾选；勾选后进入“输入框的模型选择器”，取消勾选立即移出列表并同步供应商详情；只有已连接供应商的已勾选可用语言模型参与展示。 |
| `model.startup_default` | `system_configs` | 全局启动默认模型，必须是某个已连接供应商中已勾选的可用模型；启动时Atlas默认选中，运行期切换不回写。 |
| `embedding.model` / `embedding.last_indexed_at` / `embedding.last_error` | `system_configs` | 向量检索所选供应商/模型与索引状态；向量模型只要求已连接、启用、未删除，不要求勾选为对话模型；移除配置时清空 `entity_embeddings`、`domain_embeddings` 与候选向量字段。 |
| `deleted_at` | `llm_models` | 内置与自定义模型均可软删除；注册表补种不会恢复已删除记录，重新添加可复活。 |
| `api_key_ciphertext` | `llm_providers` | 本机 AES-GCM 加密存储；接口与日志仅返回 `api_key_hint` 掩码，永不返回明文。 |
| `atlas_actions.action_type` / `status` | `atlas_actions` | 新 Action 仅 `DOMAIN_ENRICHMENT`；`INTEL_SUBMISSION` / `GRAPH_EDIT` / `DOMAIN_METADATA_EDIT` / `DOMAIN_REVISION` / `BRIEFING_GENERATION` 仅历史审计或排空。`AWAITING_CONFIRMATION → RUNNING → COMPLETED / FAILED / CANCELLED`；领域/知识提案不生成 Action。 |
| `atlas_messages.kind` / `action_id` | `atlas_messages` | `ACTION` 消息承载能力动作卡片，完整结构化结果在 `atlas_actions.result_json`；模型上下文不直接注入卡片正文。 |
| `sources.retention_state` / `excerpt_purged_at` / `saved_by_user` | `sources` | 无证据/未入候选/未收藏的 `raw_excerpt` 默认保留 30 天，由每小时清理调度器清空并置 `EXCERPT_PURGED`；待处理/仍可重试的失败信源跳过，自动重试耗尽的 `FAILED` 行不再阻止清理；用户从溯源抽屉收藏后长期保留，取消收藏后重新进入窗口；`sources` 索引与证据链永久保留。 |
| `corrected_text` | `fact_check_records` | `CONFIRM_CORRECTED` 时必填，保留用户修正后的标准表述，供审计与入库使用。 |
| `background_jobs.status` / `progress_json` / `action_id` / `candidate_id` | `background_jobs` | 领域策展、画像补齐、信源发现/审计、领域补全与领域按需采集的长任务薄表；`BRIEFING_GENERATION` 仅为历史兼容保留，不再创建；`action_id` 唯一保证重复确认幂等；领域按需采集无 Action，按 `domain_id + job_type` 保证同领域单活动任务；策展按 `candidate_id + job_type` 保证同候选单活动任务；进度与结果分别写 `progress_json` / `result_json`；不新增第二套任务账本。 |
| `briefings.status` / `(domain_id, briefing_date)` | `briefings` | 每领域每个本地日一期；`LIVE` 接受条目追加，过本地日 00:00 + 宽限期冻结为 `CLOSED`；空窗期不建期号；历史 `content_json` 只读兼容；支持整期硬删除并级联条目。 |
| `briefing_entries.kind` / `factuality` / `status` / `dedupe_key` | `briefing_entries` | append-only 条目：`NEWS`（未验证资讯）、`VERIFIED_FACT`、`CANDIDATE`、`PENDING`、`AI_INFERRED`、`SYSTEM`；历史迁移条目按原板块映射并在 `payload.legacy` 标记；事实边界与板块映射见 §7；`(briefing_id, dedupe_key)` 幂等，`seq` 游标分页；条目正文不可编辑，仅 `ACTIVE → SUPERSEDED / DISMISSED` 生命周期变化。 |

若需进一步推进，可基于当前 Schema 补充**典型查询与状态流转 SQL/伪代码**（例如 候选知识与证据校验、孤岛检测与补全状态机、候选领域晋升）或生成**ER 图说明**——你希望优先细化哪一部分？