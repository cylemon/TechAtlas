/* ============================================================================
 * TechAtlas 原型演示数据（mock-data.js）
 * ----------------------------------------------------------------------------
 * 这里集中存放 prototype/index.html 使用的全部假数据，包括：
 *   - 领域、图谱节点/连边、实体/关系溯源
 *   - 候选领域、候选知识
 *   - 每日简报（直播刊 + 历史期号 + 条目流）
 *   - 系统设置（治理参数、信源、检索工具、模型供应商、运行观测）
 *   - Atlas 会话、消息与能力 Action 卡片
 *
 * 数据是虚构的，仅用于展示 UI 组件与状态，不连接后端、不写入任何存储。
 * 如需调整演示内容，只改本文件即可，不需要动 index.html 的渲染逻辑。
 * ========================================================================== */
(function () {
  "use strict";

  const NOW = new Date();

  function pad(value) {
    return String(value).padStart(2, "0");
  }

  function localDate(dayOffset) {
    const date = new Date(NOW);
    date.setDate(date.getDate() + dayOffset);
    return `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())}`;
  }

  function at(dayOffset, hour, minute) {
    const date = new Date(NOW);
    date.setDate(date.getDate() + dayOffset);
    date.setHours(hour, minute || 0, 0, 0);
    return date.toISOString();
  }

  function deepClone(value) {
    return JSON.parse(JSON.stringify(value));
  }

  const TODAY = localDate(0);
  const YESTERDAY = localDate(-1);
  const TWO_DAYS_AGO = localDate(-2);
  const THREE_DAYS_AGO = localDate(-3);
  const FOUR_DAYS_AGO = localDate(-4);

  /* ===================== 1. 图谱节点 / 连边 ===================== */

  const RELATION_LABELS = {
    DEPENDS_ON: "依赖",
    OPTIMIZES: "优化",
    COMBINES_WITH: "融合",
    EVOLVES_FROM: "演进自",
    APPLIES_TO: "应用于",
    EVALUATED_ON: "评测于",
    IS_A: "是一种",
    PART_OF: "包含于",
    USES: "采用",
    IN_DOMAIN: "所属领域",
    CUSTOM_RELATION: "自定义关系",
  };

  function makeNode(input) {
    const entityType = input.entity_type || "CONCEPT";
    return {
      id: input.id,
      name: input.name,
      aliases: input.aliases || [],
      entity_type: entityType,
      is_custom: entityType === "CUSTOM_ENTITY",
      custom_label: input.custom_label || null,
      custom_definition: input.custom_definition || null,
      is_inferred: Boolean(input.is_inferred),
      inference_rationale: input.inference_rationale || null,
      proposed_by: input.proposed_by || "EXTRACTION",
      is_orphan: Boolean(input.is_orphan),
      is_root: Boolean(input.is_root),
      status: "VERIFIED",
      confidence_score:
        typeof input.confidence_score === "number"
          ? input.confidence_score
          : 0.9,
      self_consistency: 0.93,
      evidence_grounding: 0.92,
      ontology_alignment: 0.91,
      degree: 0,
      created_at: input.created_at || at(-18, 9, 20),
      updated_at: at(-1, 18, 10),
    };
  }

  function makeEdge(input) {
    return {
      id: input.id,
      source_entity_id: input.source,
      target_entity_id: input.target,
      relation_type: input.relation_type,
      is_custom: input.relation_type === "CUSTOM_RELATION",
      custom_label: input.custom_label || null,
      custom_definition: input.custom_definition || null,
      is_inferred: Boolean(input.is_inferred),
      inference_rationale: input.inference_rationale || null,
      proposed_by: input.proposed_by || (input.is_inferred ? "ATLAS_BRIDGE" : "EXTRACTION"),
      superseded_by_relation_id: input.superseded_by || null,
      superseded_at: input.superseded_at || null,
      status: "VERIFIED",
      confidence_score:
        typeof input.confidence_score === "number"
          ? input.confidence_score
          : 0.92,
      self_consistency: 0.94,
      evidence_grounding: 0.91,
      ontology_alignment: 0.92,
      created_at: at(-16, 10, 5),
      updated_at: at(-1, 17, 40),
      label: input.custom_label || RELATION_LABELS[input.relation_type] || input.relation_type,
    };
  }

  const aiAgentNodes = [
    makeNode({
      id: "ent_dom_ai",
      name: "AI Agent 与复合智能系统",
      entity_type: "CONCEPT",
      is_root: true,
      proposed_by: "SEED_ROOT",
      aliases: ["AI 智能体领域根节点"],
      confidence_score: 1,
    }),
    makeNode({
      id: "ent_grpo",
      name: "GRPO (群组相对策略优化)",
      entity_type: "TECHNIQUE",
      aliases: ["Group Relative Policy Optimization", "DeepSeek-GRPO"],
      confidence_score: 0.94,
    }),
    makeNode({
      id: "ent_r1",
      name: "DeepSeek-R1",
      entity_type: "APPLICATION",
      aliases: ["DeepSeek-R1-Zero", "R1 Reasoning Model"],
      confidence_score: 0.98,
    }),
    makeNode({
      id: "ent_ppo",
      name: "PPO (近端策略优化)",
      entity_type: "TECHNIQUE",
      aliases: ["Proximal Policy Optimization"],
      confidence_score: 0.95,
    }),
    makeNode({
      id: "ent_mcts",
      name: "MCTS (蒙特卡洛树搜索)",
      entity_type: "CONCEPT",
      aliases: ["Monte Carlo Tree Search", "树搜索"],
      confidence_score: 0.93,
    }),
    makeNode({
      id: "ent_flash3",
      name: "FlashAttention-3",
      entity_type: "TOOL",
      aliases: ["FA-3", "FlashAttention Hopper"],
      confidence_score: 0.92,
    }),
    makeNode({
      id: "ent_math500",
      name: "MATH-500 Benchmark",
      entity_type: "BENCHMARK",
      aliases: ["MATH-500 Test Set"],
      confidence_score: 0.96,
    }),
    makeNode({
      id: "ent_dsa",
      name: "DSA 算力加速单元",
      entity_type: "CUSTOM_ENTITY",
      custom_label: "专用算力芯片与加速核",
      custom_definition:
        "领域特有节点：面向 FP8 矩阵乘法的专用张量加速核，兼具高能效与指令级可编程性。",
      aliases: ["Domain-Specific Accelerator", "NPU Accelerator Core"],
      confidence_score: 0.88,
    }),
    makeNode({
      id: "ent_kimi",
      name: "Kimi-k1.5",
      entity_type: "APPLICATION",
      aliases: ["Moonshot Kimi-k1.5"],
      is_inferred: true,
      proposed_by: "ATLAS_ENRICHMENT",
      inference_rationale:
        "依据文献交叉检索：Kimi-k1.5 长上下文强化学习结合前向树搜索，防幻觉检索证实其与 MCTS 存在逻辑依存支撑。",
      confidence_score: 0.86,
    }),
    makeNode({
      id: "ent_moe",
      name: "稀疏专家路由 (MoE Routing)",
      entity_type: "CONCEPT",
      aliases: ["Sparse Mixture-of-Experts"],
      is_orphan: true,
      confidence_score: 0.84,
    }),
    makeNode({
      id: "ent_ttc",
      name: "推理时计算扩展 (Test-time Compute)",
      entity_type: "TECHNIQUE",
      aliases: ["Test-time Scaling", "推理时扩展"],
      is_inferred: true,
      proposed_by: "USER_DIALOGUE",
      inference_rationale:
        "用户在 Atlas 对话中确认：更多采样预算与验证器筛选是提升长程推理稳定性的关键变量。",
      confidence_score: 0.9,
    }),
    makeNode({
      id: "ent_multi_agent",
      name: "多智能体协作拓扑",
      entity_type: "CONCEPT",
      aliases: ["Multi-Agent Topology", "Agent 协作拓扑"],
      confidence_score: 0.89,
    }),
  ];

  const aiAgentEdges = [
    makeEdge({ id: "rel_ai_root_1", source: "ent_dom_ai", target: "ent_grpo", relation_type: "IN_DOMAIN" }),
    makeEdge({ id: "rel_ai_root_2", source: "ent_dom_ai", target: "ent_r1", relation_type: "IN_DOMAIN" }),
    makeEdge({ id: "rel_ai_root_3", source: "ent_dom_ai", target: "ent_flash3", relation_type: "IN_DOMAIN" }),
    makeEdge({ id: "rel_ai_root_4", source: "ent_dom_ai", target: "ent_multi_agent", relation_type: "IN_DOMAIN" }),
    makeEdge({ id: "rel_ai_1", source: "ent_grpo", target: "ent_ppo", relation_type: "EVOLVES_FROM" }),
    makeEdge({ id: "rel_ai_2", source: "ent_r1", target: "ent_grpo", relation_type: "DEPENDS_ON" }),
    makeEdge({ id: "rel_ai_3", source: "ent_grpo", target: "ent_flash3", relation_type: "USES" }),
    makeEdge({ id: "rel_ai_4", source: "ent_r1", target: "ent_math500", relation_type: "EVALUATED_ON" }),
    makeEdge({ id: "rel_ai_5", source: "ent_flash3", target: "ent_dsa", relation_type: "APPLIES_TO" }),
    makeEdge({
      id: "rel_ai_6",
      source: "ent_r1",
      target: "ent_mcts",
      relation_type: "COMBINES_WITH",
      is_inferred: true,
      confidence_score: 0.86,
      inference_rationale:
        "DeepSeek-R1 在纯 RL 自演化中涌现自检验树搜索行为，系统在严格防幻觉约束下检索到桥梁文献并生成推断边。",
    }),
    makeEdge({
      id: "rel_ai_7",
      source: "ent_kimi",
      target: "ent_mcts",
      relation_type: "DEPENDS_ON",
      is_inferred: true,
      confidence_score: 0.86,
      inference_rationale:
        "Kimi-k1.5 长上下文强化学习结合前向树搜索，防幻觉检索证实其与 MCTS 存在逻辑依存支撑。",
    }),
    makeEdge({
      id: "rel_ai_8",
      source: "ent_kimi",
      target: "ent_r1",
      relation_type: "CUSTOM_RELATION",
      custom_label: "蒸馏自",
      custom_definition: "Kimi 系列在长上下文推理蒸馏实践中参考了 R1 的冷启动与 RL 配方。",
    }),
    makeEdge({
      id: "rel_ai_9",
      source: "ent_ttc",
      target: "ent_mcts",
      relation_type: "USES",
      is_inferred: true,
      proposed_by: "USER_DIALOGUE",
      inference_rationale: "用户提议：推理时扩展通常依赖树搜索或验证器采样策略。",
      confidence_score: 0.88,
    }),
    makeEdge({ id: "rel_ai_10", source: "ent_multi_agent", target: "ent_grpo", relation_type: "DEPENDS_ON" }),
    makeEdge({
      id: "rel_ai_old",
      source: "ent_ttc",
      target: "ent_grpo",
      relation_type: "PART_OF",
      is_inferred: true,
      superseded_at: at(-2, 11, 30),
      superseded_by: "rel_ai_9",
      inference_rationale:
        "旧推断：推理时扩展是 GRPO 训练流程的一部分。该路径已被更准确的“采用 MCTS”关系替代。",
      confidence_score: 0.74,
    }),
  ];

  const embodiedNodes = [
    makeNode({ id: "ent_dom_emb", name: "具身智能与多模态机器人", entity_type: "CONCEPT", is_root: true, proposed_by: "SEED_ROOT", confidence_score: 1 }),
    makeNode({ id: "ent_rt2", name: "RT-2 (视觉-语言-动作 VLA)", entity_type: "APPLICATION", aliases: ["Robotic Transformer 2"], confidence_score: 0.95 }),
    makeNode({ id: "ent_palme", name: "PaLM-E (具身多模态主干)", entity_type: "TECHNIQUE", aliases: ["PaLM-Embodied"], confidence_score: 0.93 }),
    makeNode({ id: "ent_diffusion", name: "Diffusion Policy (动作策略)", entity_type: "TECHNIQUE", aliases: ["Diffusion for Robot Manipulation"], confidence_score: 0.94 }),
    makeNode({ id: "ent_dexcap", name: "DexCap (灵巧手触觉采集)", entity_type: "TOOL", aliases: ["Dexterous Teleoperation"], confidence_score: 0.91 }),
    makeNode({ id: "ent_unitree", name: "Unitree B2 (工业级四足平台)", entity_type: "CUSTOM_ENTITY", custom_label: "机器人本体与移动底盘", custom_definition: "面向极端地形的工业级四足本体，峰值关节扭矩 120Nm。", aliases: ["Unitree B2 Quadruped"], confidence_score: 0.92 }),
    makeNode({ id: "ent_robosuite", name: "RoboSuite (机器人仿真基准)", entity_type: "BENCHMARK", aliases: ["RoboSuite Manipulation Benchmark"], confidence_score: 0.96 }),
    makeNode({ id: "ent_sim2real", name: "Sim-to-Real 动力学泛化", entity_type: "CONCEPT", aliases: ["Domain Randomization"], is_orphan: true, confidence_score: 0.82 }),
  ];

  const embodiedEdges = [
    makeEdge({ id: "rel_emb_root_1", source: "ent_dom_emb", target: "ent_rt2", relation_type: "IN_DOMAIN" }),
    makeEdge({ id: "rel_emb_root_2", source: "ent_dom_emb", target: "ent_diffusion", relation_type: "IN_DOMAIN" }),
    makeEdge({ id: "rel_emb_1", source: "ent_rt2", target: "ent_palme", relation_type: "DEPENDS_ON" }),
    makeEdge({ id: "rel_emb_2", source: "ent_rt2", target: "ent_diffusion", relation_type: "OPTIMIZES" }),
    makeEdge({ id: "rel_emb_3", source: "ent_diffusion", target: "ent_dexcap", relation_type: "USES" }),
    makeEdge({ id: "rel_emb_4", source: "ent_rt2", target: "ent_robosuite", relation_type: "EVALUATED_ON" }),
    makeEdge({
      id: "rel_emb_5",
      source: "ent_diffusion",
      target: "ent_unitree",
      relation_type: "APPLIES_TO",
      is_inferred: true,
      inference_rationale: "动作扩散策略近期被证实可平滑迁移至四足本体全身动力学控制。",
      confidence_score: 0.87,
    }),
  ];

  const quantumNodes = [
    makeNode({ id: "ent_dom_q", name: "量子计算与超导比特", entity_type: "CONCEPT", is_root: true, proposed_by: "SEED_ROOT", confidence_score: 1 }),
    makeNode({ id: "ent_transmon", name: "超导 Transmon 量子比特", entity_type: "CONCEPT", aliases: ["Transmon Qubit"], confidence_score: 0.95 }),
    makeNode({ id: "ent_surface", name: "表面码纠错 (Surface Code QEC)", entity_type: "TECHNIQUE", aliases: ["Planar Surface Code", "Toric Code"], confidence_score: 0.93 }),
    makeNode({ id: "ent_qiskit", name: "Qiskit 量子脉冲调控", entity_type: "TOOL", aliases: ["IBM Qiskit SDK"], confidence_score: 0.94 }),
  ];

  const quantumEdges = [
    makeEdge({ id: "rel_q_root_1", source: "ent_dom_q", target: "ent_transmon", relation_type: "IN_DOMAIN" }),
    makeEdge({ id: "rel_q_1", source: "ent_surface", target: "ent_transmon", relation_type: "CUSTOM_RELATION", custom_label: "纠错保护", custom_definition: "表面码通过二维拓扑布局为超导比特提供容错保护。" }),
    makeEdge({ id: "rel_q_2", source: "ent_qiskit", target: "ent_transmon", relation_type: "CUSTOM_RELATION", custom_label: "脉冲调控", custom_definition: "Qiskit 提供脉冲级控制与电路优化能力。" }),
  ];

  const snnNodes = [
    makeNode({ id: "ent_dom_snn", name: "神经形态计算与脉冲神经网络", entity_type: "CONCEPT", is_root: true, proposed_by: "SEED_ROOT", confidence_score: 1 }),
    makeNode({ id: "ent_snn", name: "脉冲神经网络 (SNN) 基元", entity_type: "CONCEPT", aliases: ["Spiking Neural Network"], confidence_score: 0.92 }),
    makeNode({ id: "ent_event_vision", name: "事件驱动视觉传感器", entity_type: "TOOL", aliases: ["Event Camera", "DVS"], confidence_score: 0.9 }),
    makeNode({ id: "ent_loihi", name: "Loihi 2 神经形态芯片", entity_type: "CUSTOM_ENTITY", custom_label: "神经形态硬件平台", custom_definition: "支持脉冲事件原生执行的神经形态研究芯片。", confidence_score: 0.89 }),
    makeNode({ id: "ent_nm_bench", name: "N-MNIST 事件视觉基准", entity_type: "BENCHMARK", aliases: ["Neuromorphic MNIST"], confidence_score: 0.91 }),
  ];

  const snnEdges = [
    makeEdge({ id: "rel_snn_root_1", source: "ent_dom_snn", target: "ent_snn", relation_type: "IN_DOMAIN" }),
    makeEdge({ id: "rel_snn_1", source: "ent_snn", target: "ent_event_vision", relation_type: "DEPENDS_ON" }),
    makeEdge({ id: "rel_snn_2", source: "ent_snn", target: "ent_loihi", relation_type: "APPLIES_TO" }),
    makeEdge({ id: "rel_snn_3", source: "ent_snn", target: "ent_nm_bench", relation_type: "EVALUATED_ON" }),
    makeEdge({
      id: "rel_snn_4",
      source: "ent_event_vision",
      target: "ent_loihi",
      relation_type: "COMBINES_WITH",
      is_inferred: true,
      inference_rationale: "事件相机与 Loihi 2 的原生脉冲接口形成低延迟闭环，系统生成推断边。",
      confidence_score: 0.85,
    }),
  ];

  const edgeOnlyNodes = [
    makeNode({ id: "ent_dom_edge", name: "端侧推理与模型压缩", entity_type: "CONCEPT", is_root: true, proposed_by: "SEED_ROOT", confidence_score: 1 }),
  ];

  /* ===================== 2. 实体 / 关系溯源详情 ===================== */

  const evidenceSourceArxivR1 = {
    id: "evsrc_r1",
    source_kind: "ARXIV",
    external_id: "arXiv:2501.12948",
    title: "DeepSeek-R1: Incentivizing Reasoning Capability in LLMs via Reinforcement Learning",
    url: "https://arxiv.org/abs/2501.12948",
    published_at: at(-40, 8, 0),
    fetched_at: at(-2, 9, 10),
    retention_state: "ACTIVE",
    saved_by_user: false,
  };

  const evidenceSourceArxivPpo = {
    id: "evsrc_ppo",
    source_kind: "ARXIV",
    external_id: "arXiv:1707.06347",
    title: "Proximal Policy Optimization Algorithms",
    url: "https://arxiv.org/abs/1707.06347",
    published_at: at(-60, 8, 0),
    fetched_at: at(-9, 9, 10),
    retention_state: "EXCERPT_PURGED",
    saved_by_user: true,
  };

  const evidenceSourceNature = {
    id: "evsrc_nature",
    source_kind: "RSS_ATOM",
    external_id: "nature-rss-20261208",
    title: "推理时计算扩展：从采样到验证的工程化路径",
    url: "https://www.nature.com/natmachintell.rss",
    published_at: at(-1, 7, 30),
    fetched_at: at(-1, 9, 0),
    retention_state: "ACTIVE",
    saved_by_user: false,
  };

  const evidenceByNode = {
    ent_grpo: [
      {
        id: "ev_grpo_1",
        target_type: "ENTITY",
        target_id: "ent_grpo",
        source_id: evidenceSourceArxivR1.id,
        evidence_quote:
          "Instead of training a critic network as in PPO, GRPO samples a group of outputs for each question and optimizes the policy model based on relative rewards within the group.",
        verification_url: null,
        source: evidenceSourceArxivR1,
      },
      {
        id: "ev_grpo_2",
        target_type: "ENTITY",
        target_id: "ent_grpo",
        source_id: evidenceSourceArxivPpo.id,
        evidence_quote:
          "PPO proposes a novel objective with clipped probability ratios that forms a pessimistic estimate of the policy's performance; GRPO removes the value model and normalizes within sampled groups.",
        verification_url: null,
        source: evidenceSourceArxivPpo,
      },
    ],
    ent_r1: [
      {
        id: "ev_r1_1",
        target_type: "ENTITY",
        target_id: "ent_r1",
        source_id: evidenceSourceArxivR1.id,
        evidence_quote:
          "DeepSeek-R1 demonstrates that reasoning behaviors such as self-verification and search can naturally emerge with pure large-scale RL.",
        verification_url: null,
        source: evidenceSourceArxivR1,
      },
    ],
    ent_ttc: [
      {
        id: "ev_ttc_1",
        target_type: "ENTITY",
        target_id: "ent_ttc",
        source_id: evidenceSourceNature.id,
        evidence_quote:
          "推理时扩展的核心不是一味增加采样，而是把验证器质量、采样预算与延迟目标放在同一个工程闭环里权衡。",
        verification_url: null,
        source: evidenceSourceNature,
      },
    ],
    ent_moe: [
      {
        id: "ev_moe_1",
        target_type: "ENTITY",
        target_id: "ent_moe",
        source_id: evidenceSourceNature.id,
        evidence_quote:
          "稀疏专家路由通过条件计算在保持参数规模的同时降低单位 token 的算力开销，但目前缺少与长程推理稳定性的直接对照实验。",
        verification_url: null,
        source: evidenceSourceNature,
      },
    ],
  };

  const evidenceByRelation = {
    rel_ai_1: [
      {
        id: "ev_rel_ai_1",
        target_type: "RELATION",
        target_id: "rel_ai_1",
        source_id: evidenceSourceArxivR1.id,
        evidence_quote:
          "GRPO 可以看作对 PPO 价值模型的一次简化：用组内相对奖励替代 critic，同时继承 clipped objective 的稳定性。",
        verification_url: null,
        source: evidenceSourceArxivR1,
      },
    ],
    rel_ai_6: [
      {
        id: "ev_rel_ai_6",
        target_type: "RELATION",
        target_id: "rel_ai_6",
        source_id: evidenceSourceNature.id,
        evidence_quote:
          "当推理模型规模扩大后，纯 RL 训练中出现了可观测的树搜索行为，采样与验证逐步形成耦合。",
        verification_url: null,
        source: evidenceSourceNature,
      },
    ],
  };

  /* ===================== 3. 领域与信源订阅 ===================== */

  const domains = [
    {
      id: "dom-ai-agent",
      name: "AI Agent 与复合智能系统",
      accent_color: "#D9480F",
      description:
        "聚焦大模型推理机制、强化学习自主演进（GRPO/MCTS）与多智能体拓扑协同，追踪从训练范式到部署编排的完整链路。",
      aliases: ["AI 智能体", "Agentic AI"],
      scope_includes: ["大模型推理", "多智能体系统", "强化学习", "推理时计算"],
      scope_excludes: ["通用聊天机器人运营", "纯硬件供应链"],
      keywords: ["GRPO", "MCTS", "multi-agent", "reasoning"],
      core_questions: [
        "哪些训练范式能稳定提升长程推理能力？",
        "多智能体拓扑如何影响任务可靠性？",
      ],
      required_categories: ["OFFICIAL", "ACADEMIC", "CODE", "MEDIA"],
      name_basis: "用户对话提案并确认",
      creation_source: "CANDIDATE",
      charter_version: 2,
      onboarding_status: "COMPLETED",
      is_active: true,
      channels: [
        { id: "src_arxiv_ai", name: "arXiv cs.AI / cs.RO 论文流", adapter_type: "ARXIV", endpoint_or_query: "cat:cs.AI OR cat:cs.RO", source_category: "ACADEMIC", authority_tier: "PRIMARY", fetch_interval_sec: 21600, status: "ACTIVE", bound_by: "USER", auto_managed: false, coverage_status: "GOOD", last_relevant_at: at(-1, 8, 40), relevant_item_count: 18, zero_relevance_streak: 0 },
        { id: "src_nature_rss", name: "Nature Machine Intelligence RSS 流", adapter_type: "RSS_ATOM", endpoint_or_query: "https://www.nature.com/natmachintell.rss", source_category: "ACADEMIC", authority_tier: "PRIMARY", fetch_interval_sec: 43200, status: "ACTIVE", bound_by: "WORKFLOW", auto_managed: true, coverage_status: "GOOD", last_relevant_at: at(-1, 9, 0), relevant_item_count: 7, zero_relevance_streak: 0 },
        { id: "src_web_openai", name: "OpenAI News 网页监控", adapter_type: "WEB_MONITOR", endpoint_or_query: "https://openai.com/news/", source_category: "OFFICIAL", authority_tier: "PRIMARY", fetch_interval_sec: 86400, status: "ACTIVE", bound_by: "USER", auto_managed: false, coverage_status: "GOOD", last_relevant_at: at(-2, 10, 20), relevant_item_count: 3, zero_relevance_streak: 0 },
        { id: "src_github_vllm", name: "vLLM Release 动态", adapter_type: "GITHUB_TOPIC", endpoint_or_query: "vllm-project/vllm", source_category: "CODE", authority_tier: "NORMAL", fetch_interval_sec: 21600, status: "ACTIVE", bound_by: "USER", auto_managed: false, coverage_status: "GOOD", last_relevant_at: at(0, 7, 50), relevant_item_count: 4, zero_relevance_streak: 0 },
        { id: "src_s2_agents", name: "Semantic Scholar · Multi-Agent 检索", adapter_type: "SEMANTIC_SCHOLAR", endpoint_or_query: "multi-agent systems reasoning", source_category: "ACADEMIC", authority_tier: "PRIMARY", fetch_interval_sec: 86400, status: "PAUSED", bound_by: "WORKFLOW", auto_managed: true, coverage_status: "THIN", last_relevant_at: at(-2, 8, 15), relevant_item_count: 2, zero_relevance_streak: 3 },
      ],
      channel_count: 5,
      entity_count: 12,
      non_root_entity_count: 11,
      relation_count: 15,
      briefing_count: 4,
      profile_job: {
        job_id: "job_profile_ai",
        status: "COMPLETED",
        progress: { stage: "COMPLETED", percent: 100, message: "领域画像已生成" },
        error_message: null,
        created_at: at(-18, 9, 30),
        finished_at: at(-18, 9, 31),
      },
      refresh_job: null,
      source_job: null,
      pending_admission_entity_count: 2,
      pending_admission_relation_count: 1,
      pending_processing_count: 4,
      failed_processing_count: 0,
      created_at: at(-18, 9, 20),
      updated_at: at(0, 8, 55),
    },
    {
      id: "dom-embodied",
      name: "具身智能与多模态机器人",
      accent_color: "#1098AD",
      description:
        "聚焦端到端 VLA 动作策略、灵巧手触觉反馈、仿真到实机迁移及本体硬件演进。",
      aliases: ["具身智能", "VLA"],
      scope_includes: ["视觉-语言-动作模型", "灵巧操作", "Sim-to-Real"],
      scope_excludes: ["工业机械臂传统控制"],
      keywords: ["VLA", "Diffusion Policy", "dexterous manipulation"],
      core_questions: ["VLA 模型如何获得稳定的开放场景泛化？"],
      required_categories: ["ACADEMIC", "CODE", "MEDIA"],
      name_basis: "用户对话提案并确认",
      creation_source: "CANDIDATE",
      charter_version: 1,
      onboarding_status: "COMPLETED",
      is_active: true,
      channels: [
        { id: "src_arxiv_ai", name: "arXiv cs.AI / cs.RO 论文流", adapter_type: "ARXIV", endpoint_or_query: "cat:cs.AI OR cat:cs.RO", source_category: "ACADEMIC", authority_tier: "PRIMARY", fetch_interval_sec: 21600, status: "ACTIVE", bound_by: "USER", auto_managed: false, coverage_status: "GOOD", last_relevant_at: at(-1, 8, 40), relevant_item_count: 6, zero_relevance_streak: 0 },
        { id: "src_robotics_rss", name: "IEEE Spectrum Robotics RSS", adapter_type: "RSS_ATOM", endpoint_or_query: "https://spectrum.ieee.org/feeds/topic/robotics.rss", source_category: "MEDIA", authority_tier: "NORMAL", fetch_interval_sec: 43200, status: "ACTIVE", bound_by: "WORKFLOW", auto_managed: true, coverage_status: "GOOD", last_relevant_at: at(-2, 14, 5), relevant_item_count: 4, zero_relevance_streak: 0 },
      ],
      channel_count: 2,
      entity_count: 8,
      non_root_entity_count: 7,
      relation_count: 7,
      briefing_count: 1,
      profile_job: {
        job_id: "job_profile_emb",
        status: "COMPLETED",
        progress: { stage: "COMPLETED", percent: 100, message: "领域画像已生成" },
        error_message: null,
        created_at: at(-14, 10, 0),
        finished_at: at(-14, 10, 2),
      },
      refresh_job: {
        job_id: "job_refresh_emb",
        status: "COMPLETED",
        progress: { stage: "COMPLETED", percent: 100, message: "采集并分析完成" },
        result: {
          sources_total: 2,
          sources_fetched: 1,
          sources_failed: 1,
          raw_item_count: 14,
          new_source_count: 9,
          analysis_processed: 12,
          analysis_failed: 2,
          failure_messages: ["IEEE Spectrum Robotics RSS 请求超时（重试 2 次）"],
          pending_entity_count: 0,
          pending_relation_count: 0,
          pending_processing_count: 0,
        },
        error_message: null,
        created_at: at(-1, 9, 15),
        finished_at: at(-1, 9, 19),
      },
      source_job: {
        job_id: "job_source_emb",
        job_type: "SOURCE_DISCOVERY",
        status: "RUNNING",
        progress: { stage: "DISCOVERING", percent: 40, message: "正在发现代码类信源…" },
        result: null,
        error_message: null,
        created_at: at(0, 9, 20),
        finished_at: null,
      },
      pending_admission_entity_count: 0,
      pending_admission_relation_count: 0,
      pending_processing_count: 0,
      failed_processing_count: 0,
      created_at: at(-14, 9, 50),
      updated_at: at(-1, 9, 19),
    },
    {
      id: "dom-quantum",
      name: "量子计算与超导比特",
      accent_color: "#5C940D",
      description:
        "聚焦超导 Transmon 量子芯片、表面码量子纠错 (QEC) 与量子脉冲调控 SDK。",
      aliases: ["量子计算"],
      scope_includes: ["超导比特", "表面码纠错", "量子控制"],
      scope_excludes: ["量子通信工程化"],
      keywords: ["Transmon", "Surface Code", "Qiskit"],
      core_questions: ["超导路线距离实用容错还有多远？"],
      required_categories: ["ACADEMIC", "CODE", "MEDIA"],
      name_basis: "用户对话提案并确认",
      creation_source: "CANDIDATE",
      charter_version: 1,
      onboarding_status: "COMPLETED",
      is_active: false,
      channels: [
        { id: "src_qbit_rss", name: "量子位 RSS 流", adapter_type: "RSS_ATOM", endpoint_or_query: "https://www.qbitai.com/feed", source_category: "MEDIA", authority_tier: "NORMAL", fetch_interval_sec: 86400, status: "ACTIVE", bound_by: "USER", auto_managed: false, coverage_status: "THIN", last_relevant_at: at(-30, 8, 0), relevant_item_count: 0, zero_relevance_streak: 6 },
      ],
      channel_count: 1,
      entity_count: 4,
      non_root_entity_count: 3,
      relation_count: 3,
      briefing_count: 0,
      profile_job: {
        job_id: "job_profile_q",
        status: "FAILED",
        progress: { stage: "FAILED", percent: 30, message: "领域画像生成失败" },
        error_message: "模型供应商未配置：无法生成领域画像。",
        created_at: at(-13, 10, 0),
        finished_at: at(-13, 10, 1),
      },
      refresh_job: null,
      source_job: null,
      pending_admission_entity_count: 0,
      pending_admission_relation_count: 0,
      pending_processing_count: 0,
      failed_processing_count: 0,
      created_at: at(-13, 9, 40),
      updated_at: at(-8, 17, 0),
    },
    {
      id: "dom-snn",
      name: "神经形态计算与脉冲神经网络",
      accent_color: "#862E9C",
      description:
        "由候选领域晋升；聚焦脉冲神经网络、神经形态硬件与事件驱动视觉的跨域组合。",
      aliases: ["SNN", "Neuromorphic"],
      scope_includes: ["脉冲神经网络", "神经形态芯片", "事件视觉"],
      scope_excludes: ["传统 CNN 加速器"],
      keywords: ["SNN", "Loihi", "event camera"],
      core_questions: ["SNN 能否在真实机器人闭环中稳定优于传统策略网络？"],
      required_categories: ["ACADEMIC", "CODE", "MEDIA"],
      name_basis: "用户确认候选卡后创建",
      creation_source: "CANDIDATE",
      charter_version: 1,
      onboarding_status: "COMPLETED",
      is_active: true,
      channels: [
        { id: "src_arxiv_ai", name: "arXiv cs.AI / cs.RO 论文流", adapter_type: "ARXIV", endpoint_or_query: "cat:cs.AI OR cat:cs.RO", source_category: "ACADEMIC", authority_tier: "PRIMARY", fetch_interval_sec: 21600, status: "ACTIVE", bound_by: "USER", auto_managed: false, coverage_status: "GOOD", last_relevant_at: at(-1, 8, 40), relevant_item_count: 5, zero_relevance_streak: 0 },
        { id: "src_nm_rss", name: "Neuromorphic News RSS", adapter_type: "RSS_ATOM", endpoint_or_query: "https://neuromorphic.example/rss.xml", source_category: "MEDIA", authority_tier: "NORMAL", fetch_interval_sec: 43200, status: "ACTIVE", bound_by: "WORKFLOW", auto_managed: true, coverage_status: "THIN", last_relevant_at: at(-3, 11, 10), relevant_item_count: 0, zero_relevance_streak: 1 },
      ],
      channel_count: 2,
      entity_count: 5,
      non_root_entity_count: 4,
      relation_count: 5,
      briefing_count: 1,
      profile_job: {
        job_id: "job_profile_snn",
        status: "RUNNING",
        progress: { stage: "GENERATING", percent: 45, message: "Atlas 正在根据信源与候选证据生成领域画像…" },
        error_message: null,
        created_at: at(0, 8, 30),
        finished_at: null,
      },
      refresh_job: {
        job_id: "job_refresh_snn",
        status: "RUNNING",
        progress: { stage: "ANALYZING", percent: 64, message: "正在分析 8 / 12 条候选内容…" },
        result: null,
        error_message: null,
        created_at: at(0, 9, 10),
        finished_at: null,
      },
      source_job: null,
      pending_admission_entity_count: 1,
      pending_admission_relation_count: 0,
      pending_processing_count: 6,
      failed_processing_count: 0,
      created_at: at(-9, 16, 20),
      updated_at: at(0, 9, 10),
    },
    {
      id: "dom-edge",
      name: "端侧推理与模型压缩",
      accent_color: "#C2255C",
      description: null,
      aliases: [],
      scope_includes: [],
      scope_excludes: [],
      keywords: [],
      core_questions: [],
      required_categories: ["OFFICIAL", "CODE", "MEDIA", "COMMUNITY"],
      name_basis: "用户确认候选卡后创建",
      creation_source: "CANDIDATE",
      charter_version: 1,
      onboarding_status: "PENDING_SOURCES",
      is_active: true,
      channels: [],
      channel_count: 0,
      entity_count: 1,
      non_root_entity_count: 0,
      relation_count: 0,
      briefing_count: 0,
      profile_job: {
        job_id: "job_profile_edge",
        status: "PENDING",
        progress: { stage: "QUEUED", percent: 0, message: "等待生成领域画像" },
        error_message: null,
        created_at: at(0, 9, 0),
        finished_at: null,
      },
      refresh_job: null,
      source_job: null,
      pending_admission_entity_count: 0,
      pending_admission_relation_count: 0,
      pending_processing_count: 0,
      failed_processing_count: 0,
      created_at: at(0, 8, 58),
      updated_at: at(0, 8, 58),
    },
  ];

  const domainSourceRejections = {
    "dom-ai-agent": [
      {
        rejection_id: "rej_ai_user_1",
        domain_id: "dom-ai-agent",
        source_key: "rss:reddit.com/r/MachineLearning",
        source_name: "Reddit r/MachineLearning 社区流",
        adapter_type: "RSS_ATOM",
        endpoint_or_query: "https://www.reddit.com/r/MachineLearning/.rss",
        source_category: "COMMUNITY",
        origin: "USER",
        reason: "用户认为社区讨论噪音过大。",
        created_at: at(-10, 15, 0),
        expires_at: null,
      },
      {
        rejection_id: "rej_ai_workflow_1",
        domain_id: "dom-ai-agent",
        source_key: "rss:ainews.example",
        source_name: "AI News 聚合站",
        adapter_type: "RSS_ATOM",
        endpoint_or_query: "https://ainews.example/feed",
        source_category: "MEDIA",
        origin: "WORKFLOW",
        reason: "探测样本相关命中率 0.21，低于绑定阈值。",
        created_at: at(-9, 11, 30),
        expires_at: at(21, 11, 30),
      },
    ],
  };

  /* ===================== 4. 数据信源通道 ===================== */

  const bound = (id, name, isActive, boundBy, coverage, extra) =>
    Object.assign(
      {
        id,
        name,
        is_active: isActive,
        bound_by: boundBy,
        auto_managed: boundBy === "WORKFLOW",
        coverage_status: coverage,
        last_relevant_at: at(-1, 8, 40),
        relevant_item_count: 6,
        zero_relevance_streak: 0,
      },
      extra || {},
    );

  const sources = [
    {
      id: "src_arxiv_ai",
      name: "arXiv cs.AI / cs.RO 论文流",
      adapter_type: "ARXIV",
      endpoint_or_query: "cat:cs.AI OR cat:cs.RO",
      source_category: "ACADEMIC",
      authority_tier: "PRIMARY",
      adapter_config: { categories: ["cs.AI", "cs.RO"], max_results: 50, sort_by: "submittedDate" },
      fetch_interval_sec: 21600,
      status: "ACTIVE",
      created_by: "USER",
      auto_managed: false,
      validation_status: "VALID",
      quality_score: 0.86,
      last_validated_at: at(-3, 10, 0),
      retired_at: null,
      retire_reason: null,
      last_attempt_at: at(0, 9, 0),
      last_fetched_at: at(0, 9, 0),
      last_error: null,
      consecutive_failures: 0,
      scheduled: true,
      schedule_reason: "SCHEDULED",
      bound_domains: [
        bound("dom-ai-agent", "AI Agent 与复合智能系统", true, "USER", "覆盖良好", { relevant_item_count: 18 }),
        bound("dom-embodied", "具身智能与多模态机器人", true, "USER", "覆盖良好", { relevant_item_count: 6 }),
        bound("dom-snn", "神经形态计算与脉冲神经网络", true, "USER", "部分覆盖", { relevant_item_count: 5 }),
      ],
      bound_domain_count: 3,
      active_bound_domain_count: 3,
      active_job: null,
    },
    {
      id: "src_nature_rss",
      name: "Nature Machine Intelligence RSS 流",
      adapter_type: "RSS_ATOM",
      endpoint_or_query: "https://www.nature.com/natmachintell.rss",
      source_category: "ACADEMIC",
      authority_tier: "PRIMARY",
      adapter_config: { include_keywords: ["agent", "reasoning", "robot"], exclude_keywords: [] },
      fetch_interval_sec: 43200,
      status: "ACTIVE",
      created_by: "WORKFLOW",
      auto_managed: true,
      validation_status: "VALID",
      quality_score: 0.74,
      last_validated_at: at(-6, 14, 20),
      retired_at: null,
      retire_reason: null,
      last_attempt_at: at(0, 8, 30),
      last_fetched_at: at(0, 8, 30),
      last_error: null,
      consecutive_failures: 0,
      scheduled: true,
      schedule_reason: "SCHEDULED",
      bound_domains: [bound("dom-ai-agent", "AI Agent 与复合智能系统", true, "WORKFLOW", "部分覆盖")],
      bound_domain_count: 1,
      active_bound_domain_count: 1,
      active_job: null,
    },
    {
      id: "src_s2_agents",
      name: "Semantic Scholar · Multi-Agent 检索",
      adapter_type: "SEMANTIC_SCHOLAR",
      endpoint_or_query: "multi-agent systems reasoning",
      source_category: "ACADEMIC",
      authority_tier: "PRIMARY",
      adapter_config: { fields: ["title", "abstract", "url", "publicationDate", "externalIds"], max_results: 40 },
      fetch_interval_sec: 86400,
      status: "PAUSED",
      created_by: "WORKFLOW",
      auto_managed: true,
      validation_status: "UNVERIFIED",
      quality_score: 0.61,
      last_validated_at: at(-10, 11, 0),
      retired_at: null,
      retire_reason: null,
      last_attempt_at: at(-2, 8, 15),
      last_fetched_at: at(-3, 8, 15),
      last_error: "Semantic Scholar 公共接口限流：429 Too Many Requests",
      consecutive_failures: 2,
      scheduled: false,
      schedule_reason: "PAUSED",
      bound_domains: [bound("dom-ai-agent", "AI Agent 与复合智能系统", true, "WORKFLOW", "覆盖不足", { relevant_item_count: 2, zero_relevance_streak: 3 })],
      bound_domain_count: 1,
      active_bound_domain_count: 1,
      active_job: null,
    },
    {
      id: "src_web_openai",
      name: "OpenAI News 网页监控",
      adapter_type: "WEB_MONITOR",
      endpoint_or_query: "https://openai.com/news/",
      source_category: "OFFICIAL",
      authority_tier: "PRIMARY",
      adapter_config: { format: "css", item_selector: "article", title_selector: "h3", link_selector: "a", content_selector: "p", include_keywords: ["reasoning", "agent"], exclude_keywords: [] },
      fetch_interval_sec: 86400,
      status: "ACTIVE",
      created_by: "USER",
      auto_managed: false,
      validation_status: "VALID",
      quality_score: 0.78,
      last_validated_at: at(-4, 15, 10),
      retired_at: null,
      retire_reason: null,
      last_attempt_at: at(0, 9, 12),
      last_fetched_at: at(-1, 9, 12),
      last_error: null,
      consecutive_failures: 0,
      scheduled: true,
      schedule_reason: "SCHEDULED",
      bound_domains: [bound("dom-ai-agent", "AI Agent 与复合智能系统", true, "WORKFLOW", "部分覆盖", { relevant_item_count: 3 })],
      bound_domain_count: 1,
      active_bound_domain_count: 1,
      active_job: { job_id: "job_fetch_9f2c", trigger_source: "MANUAL", status: "RUNNING", started_at: at(0, 9, 12) },
    },
    {
      id: "src_github_vllm",
      name: "vLLM Release 动态",
      adapter_type: "GITHUB_TOPIC",
      endpoint_or_query: "vllm-project/vllm",
      source_category: "CODE",
      authority_tier: "NORMAL",
      adapter_config: { kind: "repo", events: ["release", "commit"] },
      fetch_interval_sec: 21600,
      status: "ACTIVE",
      created_by: "USER",
      auto_managed: false,
      validation_status: "VALID",
      quality_score: 0.92,
      last_validated_at: at(-2, 9, 0),
      retired_at: null,
      retire_reason: null,
      last_attempt_at: at(0, 7, 50),
      last_fetched_at: at(0, 7, 50),
      last_error: null,
      consecutive_failures: 0,
      scheduled: true,
      schedule_reason: "SCHEDULED",
      bound_domains: [bound("dom-ai-agent", "AI Agent 与复合智能系统", true, "USER", "覆盖良好", { relevant_item_count: 4 })],
      bound_domain_count: 1,
      active_bound_domain_count: 1,
      active_job: null,
    },
    {
      id: "src_qbit_rss",
      name: "量子位 RSS 流",
      adapter_type: "RSS_ATOM",
      endpoint_or_query: "https://www.qbitai.com/feed",
      source_category: "MEDIA",
      authority_tier: "NORMAL",
      adapter_config: { include_keywords: ["量子", "qubit"], exclude_keywords: ["招聘", "广告"] },
      fetch_interval_sec: 86400,
      status: "ACTIVE",
      created_by: "USER",
      auto_managed: false,
      validation_status: "FAILED",
      quality_score: 0.35,
      last_validated_at: at(-35, 10, 0),
      retired_at: null,
      retire_reason: null,
      last_attempt_at: null,
      last_fetched_at: at(-30, 8, 0),
      last_error: "最近 5 条样本中 4 条与量子计算无关，相关命中率过低。",
      consecutive_failures: 4,
      scheduled: false,
      schedule_reason: "NO_ACTIVE_DOMAIN",
      bound_domains: [bound("dom-quantum", "量子计算与超导比特", false, "USER", "覆盖不足", { relevant_item_count: 1, zero_relevance_streak: 6, last_relevant_at: at(-30, 8, 0) })],
      bound_domain_count: 1,
      active_bound_domain_count: 0,
      active_job: null,
    },
    {
      id: "src_retired_arxiv",
      name: "arXiv cs.LG 论文流（旧）",
      adapter_type: "ARXIV",
      endpoint_or_query: "cat:cs.LG",
      source_category: "ACADEMIC",
      authority_tier: "PRIMARY",
      adapter_config: { categories: ["cs.LG"], max_results: 30, sort_by: "relevance" },
      fetch_interval_sec: 43200,
      status: "PAUSED",
      created_by: "WORKFLOW",
      auto_managed: true,
      validation_status: "VALID",
      quality_score: 0.58,
      last_validated_at: at(-50, 9, 0),
      retired_at: at(-12, 16, 0),
      retire_reason: "连续 20 次零相关命中，且已有覆盖率更高的替代信源。",
      last_attempt_at: at(-12, 8, 0),
      last_fetched_at: at(-13, 8, 0),
      last_error: null,
      consecutive_failures: 0,
      scheduled: false,
      schedule_reason: "PAUSED",
      bound_domains: [],
      bound_domain_count: 0,
      active_bound_domain_count: 0,
      active_job: null,
    },
  ];

  const sourceEvents = {
    src_arxiv_ai: [
      { id: "evt_a1", domain_id: "dom-ai-agent", candidate_id: null, data_source_id: "src_arxiv_ai", source_name: "arXiv cs.AI / cs.RO 论文流", action: "BIND", actor: "USER", reason: "用户手动绑定 AI Agent 领域。", created_at: at(-18, 9, 25) },
      { id: "evt_a2", domain_id: "dom-embodied", candidate_id: null, data_source_id: "src_arxiv_ai", source_name: "arXiv cs.AI / cs.RO 论文流", action: "BIND", actor: "WORKFLOW", reason: "候选章程与领域范围高度匹配，信源管理自动绑定。", created_at: at(-14, 10, 5) },
      { id: "evt_a3", domain_id: "dom-snn", candidate_id: null, data_source_id: "src_arxiv_ai", source_name: "arXiv cs.AI / cs.RO 论文流", action: "BIND", actor: "WORKFLOW", reason: "候选卡信源方案贡献来源，创建领域时自动绑定。", created_at: at(-9, 16, 21) },
    ],
    src_nature_rss: [
      { id: "evt_n1", domain_id: "dom-ai-agent", candidate_id: null, data_source_id: "src_nature_rss", source_name: "Nature Machine Intelligence RSS 流", action: "CREATE", actor: "WORKFLOW", reason: "领域缺少权威期刊来源，自动发现并创建。", created_at: at(-16, 11, 0) },
      { id: "evt_n2", domain_id: "dom-ai-agent", candidate_id: null, data_source_id: "src_nature_rss", source_name: "Nature Machine Intelligence RSS 流", action: "BIND", actor: "WORKFLOW", reason: "探测样本相关命中率 0.74，满足绑定阈值。", created_at: at(-16, 11, 2) },
    ],
    src_s2_agents: [
      { id: "evt_s1", domain_id: "dom-ai-agent", candidate_id: null, data_source_id: "src_s2_agents", source_name: "Semantic Scholar · Multi-Agent 检索", action: "BIND", actor: "WORKFLOW", reason: "补齐多智能体方向的学术检索覆盖。", created_at: at(-12, 10, 30) },
      { id: "evt_s2", domain_id: "dom-ai-agent", candidate_id: null, data_source_id: "src_s2_agents", source_name: "Semantic Scholar · Multi-Agent 检索", action: "PAUSE", actor: "WORKFLOW", reason: "连续限流失败且近期零相关命中，暂停以等待人工复核。", created_at: at(-2, 8, 20) },
    ],
    src_web_openai: [
      { id: "evt_w1", domain_id: "dom-ai-agent", candidate_id: null, data_source_id: "src_web_openai", source_name: "OpenAI News 网页监控", action: "CREATE", actor: "USER", reason: "用户手动添加官方网页监控。", created_at: at(-8, 14, 0) },
      { id: "evt_w2", domain_id: "dom-ai-agent", candidate_id: null, data_source_id: "src_web_openai", source_name: "OpenAI News 网页监控", action: "BIND", actor: "USER", reason: "用户手动绑定 AI Agent 领域。", created_at: at(-8, 14, 1) },
    ],
    src_qbit_rss: [
      { id: "evt_q1", domain_id: "dom-quantum", candidate_id: null, data_source_id: "src_qbit_rss", source_name: "量子位 RSS 流", action: "BIND", actor: "USER", reason: "创建量子领域时手动绑定。", created_at: at(-13, 9, 45) },
      { id: "evt_q2", domain_id: "dom-quantum", candidate_id: null, data_source_id: "src_qbit_rss", source_name: "量子位 RSS 流", action: "PAUSE", actor: "SYSTEM", reason: "领域已停用，暂停参与定时采集。", created_at: at(-8, 17, 0) },
    ],
  };

  /* ===================== 5. 候选领域 ===================== */

  const candidates = [
    {
      id: "cand-neuromorphic",
      candidate_name: "神经形态计算与脉冲神经网络 (SNN)",
      accent_color: "#862E9C",
      normalized_key: "神经形态计算与脉冲神经网络",
      origins: ["SCOUT"],
      origin_session_id: null,
      origin_context: {},
      duplicate_hints: [
        { kind: "DOMAIN", id: "dom-embodied", name: "具身智能与多模态机器人", similarity: 0.82, matched_by: "vector" },
      ],
      status: "PENDING_CONFIRMATION",
      judgment_status: "ACCEPTED",
      rejudging: false,
      judgment: {
        judgment_id: "jdg_neuromorphic",
        proposal_kind: "DOMAIN",
        origin: "SCOUT",
        status: "ACCEPTED",
        verdict: "DOMAIN",
        reasons: ["跨域组合稳定出现", "已有明确研究社区", "可匹配可探测信源"],
        validation: {},
        web_verification: {},
        judged_at: at(-1, 15, 20),
      },
      description:
        "研究脉冲神经网络、事件驱动视觉与神经形态硬件在低功耗机器人闭环中的交叉应用，关注从算法到芯片的协同设计。",
      aliases: ["SNN", "Neuromorphic Computing"],
      scope_includes: ["脉冲神经网络", "事件驱动视觉", "神经形态芯片"],
      scope_excludes: ["传统 CNN 加速器"],
      keywords: ["SNN", "Loihi", "event camera"],
      core_questions: ["SNN 能否在真实机器人闭环中稳定优于传统策略网络？"],
      name_basis: "领域侦察从多篇具身智能论文中识别出稳定的跨域组合",
      curator_rationale:
        "该方向在具身智能低功耗控制相关论文中反复出现，且已有可探测的学术与产业信源。",
      admission: {
        decision: "DOMAIN",
        reasons: ["跨域组合稳定出现", "已有明确研究社区", "可匹配可探测信源"],
        related_domain_id: null,
        related_domain_name: null,
        related_candidate_id: null,
        checked_at: at(-1, 15, 20),
        mode: "LLM",
        hard_errors: [],
      },
      validation: {
        hard_errors: [],
        charter_errors: [],
        admission_errors: [],
        warnings: [],
        ready: true,
        user_edited_fields: [],
        mode: "LLM",
        checked_at: at(-1, 15, 20),
      },
      source_need: { preferred_adapters: ["ARXIV", "RSS_ATOM"], query_hints: ["spiking neural network", "neuromorphic robotics"], required_categories: ["OFFICIAL", "CODE", "MEDIA", "COMMUNITY"] },
      source_plan: {
        items: [
          {
            mode: "EXISTING",
            existing_source_id: "src_arxiv_ai",
            suggestion_id: null,
            origin: "USER",
            name: "arXiv cs.AI / cs.RO 论文流",
            adapter_type: "ARXIV",
            endpoint_or_query: "cat:cs.AI OR cat:cs.RO",
            source_category: "ACADEMIC",
            adapter_config: { categories: ["cs.AI", "cs.RO"], max_results: 50, sort_by: "submittedDate" },
            fetch_interval_sec: 21600,
            rationale: "覆盖事件驱动视觉与机器人控制的交叉论文。",
            validation_status: "VALID",
            quality_score: 0.86,
            probe_summary: "5 条样本中 3 条命中 SNN/事件视觉关键词。",
            probed_at: at(-1, 15, 10),
          },
          {
            mode: "NEW",
            existing_source_id: null,
            suggestion_id: "sugg_nm_news",
            origin: "WORKFLOW",
            name: "Neuromorphic News RSS",
            adapter_type: "RSS_ATOM",
            endpoint_or_query: "https://neuromorphic.example/rss.xml",
            source_category: "MEDIA",
            adapter_config: { include_keywords: ["neuromorphic", "spiking"], exclude_keywords: [] },
            fetch_interval_sec: 43200,
            rationale: "补充神经形态硬件与产业动态。",
            validation_status: "VALID",
            quality_score: 0.68,
            probe_summary: "5 条样本中 3 条命中神经形态关键词，来源更新频率稳定。",
            probed_at: at(-1, 15, 11),
          },
        ],
        status: "READY",
        rationale: "1 个已有信源 + 1 个信源管理建议新信源；均完成采样探测。",
        checked_at: at(-1, 15, 15),
      },
      source_plan_status: "READY",
      user_rejected_source_ids: [],
      duplicate_domain_id: null,
      duplicate_candidate_id: null,
      charter_version: 1,
      curated_at: at(-1, 15, 18),
      cross_domain_scenario:
        "具身智能的低功耗控制需求与事件驱动视觉形成稳定的跨域组合，SNN 是连接算法与神经形态硬件的关键中间层。",
      recommendation_level: "HIGH",
      scout_confidence: 0.81,
      scout_rationale:
        "近两周 4 篇具身智能论文引用事件相机与脉冲控制；产业侧出现神经形态芯片的机器人演示。",
      scout_evidence_quotes: [
        {
          source_id: "src_arxiv_ai",
          quote:
            "Spike-based event-driven policies reduced control latency by 38% on a low-power quadruped platform while maintaining task success.",
        },
        {
          source_id: "src_arxiv_ai",
          quote:
            "We combine an event camera with a spiking actor-critic controller to close the perception-action loop on neuromorphic hardware.",
        },
      ],
      supporting_source_count: 4,
      supporting_sources: [
        { evidence_source_id: "es_snn_1", title: "Event-driven policies for low-power quadruped control", url: "https://arxiv.org/abs/2601.01234", channel_id: "src_arxiv_ai", channel_name: "arXiv cs.AI / cs.RO 论文流", published_at: at(-3, 8, 30), fetched_at: at(-2, 9, 0) },
        { evidence_source_id: "es_snn_2", title: "Neuromorphic hardware for robot perception", url: "https://www.nature.com/articles/example-snn", channel_id: "src_nature_rss", channel_name: "Nature Machine Intelligence RSS 流", published_at: at(-5, 10, 0), fetched_at: at(-4, 9, 0) },
        { evidence_source_id: "es_snn_3", title: "Spiking actor-critic on Loihi 2", url: "https://arxiv.org/abs/2601.04567", channel_id: "src_arxiv_ai", channel_name: "arXiv cs.AI / cs.RO 论文流", published_at: at(-8, 8, 0), fetched_at: at(-7, 9, 0) },
        { evidence_source_id: "es_snn_4", title: "Event cameras enter industrial robotics", url: "https://spectrum.ieee.org/example-event-camera", channel_id: "src_robotics_rss", channel_name: "IEEE Spectrum Robotics RSS", published_at: at(-10, 12, 0), fetched_at: at(-9, 9, 0) },
      ],
      origin_domains: [
        { domain_id: "dom-embodied", domain_name: "具身智能与多模态机器人", scenario: "低功耗机器人控制", first_seen_at: at(-12, 10, 0), last_seen_at: at(-1, 15, 10), is_deleted: false },
      ],
      promoted_domain_id: null,
      first_seen_at: at(-12, 10, 0),
      last_seen_at: at(-1, 15, 10),
      last_scouted_at: at(-1, 15, 10),
    },
    {
      id: "cand-world-model",
      candidate_name: "世界模型与具身规划",
      accent_color: "#1C7ED6",
      normalized_key: "世界模型与具身规划",
      origins: ["CONVERSATION"],
      origin_session_id: "sess_agent_arch",
      origin_context: {},
      duplicate_hints: [],
      status: "PENDING_CONFIRMATION",
      judgment_status: null,
      rejudging: false,
      judgment: null,
      description: null,
      aliases: [],
      scope_includes: [],
      scope_excludes: [],
      keywords: [],
      core_questions: [],
      name_basis: "用户对话提案",
      curator_rationale: null,
      admission: {
        decision: null,
        reasons: [],
        related_domain_id: null,
        related_domain_name: null,
        related_candidate_id: null,
        checked_at: null,
        mode: "PENDING_CURATION",
        hard_errors: [],
      },
      validation: {
        hard_errors: [],
        charter_errors: [],
        admission_errors: [],
        warnings: [],
        ready: null,
        user_edited_fields: [],
        mode: "PENDING_CURATION",
        checked_at: null,
      },
      source_need: { preferred_adapters: ["ARXIV"], query_hints: ["world model", "embodied planning"], required_categories: ["OFFICIAL", "CODE", "MEDIA", "COMMUNITY"] },
      source_plan: {
        items: [
          {
            mode: "EXISTING",
            existing_source_id: "src_arxiv_ai",
            suggestion_id: null,
            origin: "USER",
            name: "arXiv cs.AI / cs.RO 论文流",
            adapter_type: "ARXIV",
            endpoint_or_query: "cat:cs.AI OR cat:cs.RO",
            source_category: "ACADEMIC",
            adapter_config: { categories: ["cs.AI", "cs.RO"], max_results: 50, sort_by: "submittedDate" },
            fetch_interval_sec: 21600,
            rationale: "可覆盖世界模型与规划交叉论文。",
            validation_status: "VALID",
            quality_score: 0.86,
            probe_summary: "",
            probed_at: null,
          },
        ],
        status: "DISCOVERING",
        rationale: "正在后台发现更匹配的补充信源。",
        checked_at: at(0, 8, 40),
      },
      source_plan_status: "DISCOVERING",
      user_rejected_source_ids: [],
      duplicate_domain_id: null,
      duplicate_candidate_id: null,
      charter_version: 0,
      curated_at: null,
      cross_domain_scenario:
        "世界模型正在从视频生成扩展到具身规划：用可预测的环境表征替代在线试错，与现有 VLA 方向形成互补。",
      recommendation_level: "MEDIUM",
      scout_confidence: 0.67,
      scout_rationale: "用户主动提出，已有初步论文线索，但社区边界仍在形成。",
      scout_evidence_quotes: [],
      supporting_source_count: 1,
      supporting_sources: [
        { evidence_source_id: "es_wm_1", title: "World models as embodied planners", url: "https://arxiv.org/abs/2601.07890", channel_id: "src_arxiv_ai", channel_name: "arXiv cs.AI / cs.RO 论文流", published_at: at(-2, 8, 0), fetched_at: at(-1, 9, 0) },
      ],
      origin_domains: [
        { domain_id: "dom-embodied", domain_name: "具身智能与多模态机器人", scenario: "VLA 规划能力补充", first_seen_at: at(0, 8, 36), last_seen_at: at(0, 8, 36), is_deleted: false },
        { domain_id: "dom-ai-agent", domain_name: "AI Agent 与复合智能系统", scenario: "长程推理与规划", first_seen_at: at(0, 8, 36), last_seen_at: at(0, 8, 36), is_deleted: false },
      ],
      promoted_domain_id: null,
      first_seen_at: at(0, 8, 36),
      last_seen_at: at(0, 8, 36),
      last_scouted_at: null,
    },
    {
      id: "cand-agent-identity",
      candidate_name: "Agent 身份与授权协议",
      accent_color: "#5F3DC4",
      normalized_key: "agent 身份与授权协议",
      origins: ["SCOUT"],
      origin_session_id: null,
      origin_context: {},
      duplicate_hints: [
        { kind: "DOMAIN", id: "dom-ai-agent", name: "AI Agent 与复合智能系统", similarity: 0.79, matched_by: "vector" },
        { kind: "CANDIDATE", id: "cand-multi-agent-security", name: "多智能体安全与授权", similarity: 0.88, matched_by: "vector" },
      ],
      status: "PENDING_CONFIRMATION",
      judgment_status: "JUDGING",
      rejudging: true,
      judgment: {
        judgment_id: "jdg_agent_identity",
        proposal_kind: "DOMAIN",
        origin: "SCOUT",
        status: "JUDGING",
        verdict: "KNOWLEDGE_POINT",
        reasons: ["更接近知识点而非独立领域", "与已有候选高度相似"],
        validation: {},
        web_verification: {},
        judged_at: at(-1, 11, 0),
      },
      description:
        "面向跨组织 Agent 协作的身份、授权与审计协议，覆盖 Agent 身份标识、最小权限委派与行为可追溯性。",
      aliases: ["Agent Identity", "Agent Authorization"],
      scope_includes: ["Agent 身份标识", "权限委派", "协作审计"],
      scope_excludes: ["传统 IAM 产品评测"],
      keywords: ["agent identity", "delegation", "audit"],
      core_questions: ["跨组织 Agent 协作的最小授权模型是什么？"],
      name_basis: "领域侦察从多智能体安全与协议论文中归纳",
      curator_rationale: "方向明确，但可能与已有候选“多智能体安全与授权”高度重叠。",
      admission: {
        decision: "KNOWLEDGE_POINT",
        reasons: ["更接近知识点而非独立领域", "与已有候选高度相似"],
        related_domain_id: null,
        related_domain_name: null,
        related_candidate_id: "cand-multi-agent-security",
        checked_at: at(-1, 11, 0),
        mode: "LLM",
        hard_errors: [],
      },
      validation: {
        hard_errors: [],
        charter_errors: [],
        admission_errors: [],
        warnings: ["与已有候选相似度较高，仅提示，不自动合并。"],
        ready: false,
        rejudging: true,
        user_edited_fields: [],
        mode: "LLM",
        checked_at: at(-1, 11, 0),
      },
      source_need: { preferred_adapters: ["ARXIV", "GITHUB_TOPIC"], query_hints: ["agent identity", "delegated authorization"], required_categories: ["OFFICIAL", "CODE", "MEDIA", "COMMUNITY"] },
      source_plan: {
        items: [
          {
            mode: "EXISTING",
            existing_source_id: "src_arxiv_ai",
            suggestion_id: null,
            origin: "USER",
            name: "arXiv cs.AI / cs.RO 论文流",
            adapter_type: "ARXIV",
            endpoint_or_query: "cat:cs.AI OR cat:cs.RO",
            source_category: "ACADEMIC",
            adapter_config: { categories: ["cs.AI", "cs.RO"], max_results: 50, sort_by: "submittedDate" },
            fetch_interval_sec: 21600,
            rationale: "覆盖协议与安全论文。",
            validation_status: "VALID",
            quality_score: 0.86,
            probe_summary: "5 条样本中 2 条命中 agent identity。",
            probed_at: at(-1, 10, 50),
          },
          {
            mode: "NEW",
            existing_source_id: null,
            suggestion_id: "sugg_agent_protocol",
            origin: "WORKFLOW",
            name: "Agent Protocol GitHub Releases",
            adapter_type: "GITHUB_TOPIC",
            endpoint_or_query: "agentprotocol/agent-protocol",
            source_category: "CODE",
            adapter_config: { kind: "repo", events: ["release"] },
            fetch_interval_sec: 43200,
            rationale: "跟踪协议实现的版本变化。",
            validation_status: "VALID",
            quality_score: 0.71,
            probe_summary: "最近 3 个 Release 均与 Agent 授权接口相关。",
            probed_at: at(-1, 10, 52),
          },
        ],
        status: "READY",
        rationale: "已有 1 个学术信源，并补充 1 个协议实现信源。",
        checked_at: at(-1, 10, 55),
      },
      source_plan_status: "READY",
      user_rejected_source_ids: [],
      duplicate_domain_id: null,
      duplicate_candidate_id: "cand-multi-agent-security",
      charter_version: 1,
      curated_at: at(-1, 10, 58),
      cross_domain_scenario:
        "多智能体安全与身份协议正在与支付、浏览器自动化等场景交叉，可能形成独立的研究与工程方向。",
      recommendation_level: "EXPLORATORY",
      scout_confidence: 0.58,
      scout_rationale: "方向有潜力，但当前证据主要来自协议仓库，学术社区尚不清晰。",
      scout_evidence_quotes: [
        { source_id: "src_arxiv_ai", quote: "Delegated authorization for autonomous agents requires scoped credentials and auditable action traces." },
      ],
      supporting_source_count: 3,
      supporting_sources: [
        { evidence_source_id: "es_id_1", title: "Delegated authorization for autonomous agents", url: "https://arxiv.org/abs/2601.02345", channel_id: "src_arxiv_ai", channel_name: "arXiv cs.AI / cs.RO 论文流", published_at: at(-4, 8, 0), fetched_at: at(-3, 9, 0) },
        { evidence_source_id: "es_id_2", title: "Agent Protocol v0.6 release", url: "https://github.com/agentprotocol/agent-protocol/releases", channel_id: "src_github_vllm", channel_name: "vLLM Release 动态", published_at: at(-6, 12, 0), fetched_at: at(-5, 9, 0) },
        { evidence_source_id: "es_id_3", title: "Auditable agent actions", url: "https://example.org/auditable-agents", channel_id: "src_web_openai", channel_name: "OpenAI News 网页监控", published_at: at(-9, 10, 0), fetched_at: at(-8, 9, 0) },
      ],
      origin_domains: [
        { domain_id: "dom-ai-agent", domain_name: "AI Agent 与复合智能系统", scenario: "多智能体协作安全", first_seen_at: at(-6, 12, 0), last_seen_at: at(-1, 10, 50), is_deleted: false },
      ],
      promoted_domain_id: null,
      first_seen_at: at(-6, 12, 0),
      last_seen_at: at(-1, 10, 50),
      last_scouted_at: at(-1, 10, 50),
    },
    {
      id: "cand-zk-accelerator",
      candidate_name: "zkVM 硬件加速",
      accent_color: "#E67700",
      normalized_key: "zkvm 硬件加速",
      origins: ["SCOUT"],
      origin_session_id: null,
      origin_context: {},
      duplicate_hints: [],
      status: "PENDING_CONFIRMATION",
      judgment_status: "NEEDS_FIX",
      rejudging: false,
      judgment: {
        judgment_id: "jdg_zk_accelerator",
        proposal_kind: "DOMAIN",
        origin: "SCOUT",
        status: "NEEDS_FIX",
        verdict: "INSUFFICIENT",
        reasons: ["支持来源少于 2 篇", "研究社区信号不足"],
        validation: {},
        web_verification: {},
        judged_at: at(-1, 9, 30),
      },
      description:
        "面向零知识虚拟机的专用加速架构，关注证明生成吞吐、内存带宽与密码学原语的硬件协同。",
      aliases: ["zkVM Acceleration"],
      scope_includes: ["零知识证明", "专用加速器", "密码学原语"],
      scope_excludes: ["通用 GPU 评测"],
      keywords: ["zkVM", "SNARK", "accelerator"],
      core_questions: ["zkVM 证明生成的硬件瓶颈在哪里？"],
      name_basis: "领域侦察从密码学与硬件论文中归纳",
      curator_rationale: null,
      admission: {
        decision: "INSUFFICIENT",
        reasons: ["支持来源少于 2 篇", "研究社区信号不足"],
        related_domain_id: null,
        related_domain_name: null,
        related_candidate_id: null,
        checked_at: at(-1, 9, 30),
        mode: "DETERMINISTIC_FALLBACK",
        hard_errors: [],
      },
      validation: {
        hard_errors: [],
        charter_errors: ["领域章程信息不足：缺少核心问题。"],
        admission_errors: [],
        warnings: ["仅 1 篇支持来源", "未探测到稳定的研究者社区"],
        ready: false,
        user_edited_fields: [],
        mode: "LLM",
        checked_at: at(-1, 9, 30),
      },
      source_need: { preferred_adapters: ["ARXIV", "GITHUB_TOPIC"], query_hints: ["zkVM", "proof acceleration"], required_categories: ["OFFICIAL", "CODE", "MEDIA", "COMMUNITY"] },
      source_plan: {
        items: [
          {
            mode: "NEW",
            existing_source_id: null,
            suggestion_id: "sugg_zk_proofs",
            origin: "WORKFLOW",
            name: "ePrint 密码学论文流",
            adapter_type: "RSS_ATOM",
            endpoint_or_query: "https://eprint.iacr.org/rss.xml",
            source_category: "ACADEMIC",
            adapter_config: { include_keywords: ["zkVM", "SNARK"], exclude_keywords: [] },
            fetch_interval_sec: 86400,
            rationale: "补充密码学预印本源。",
            validation_status: "VALID",
            quality_score: 0.66,
            probe_summary: "5 条样本中 2 条命中 zkVM 关键词。",
            probed_at: at(-1, 9, 20),
          },
        ],
        status: "STALE",
        rationale: "仅探测到一个可用的新信源。",
        checked_at: at(-1, 9, 22),
      },
      source_plan_status: "STALE",
      user_rejected_source_ids: ["sugg_zk_blog"],
      duplicate_domain_id: null,
      duplicate_candidate_id: null,
      charter_version: 1,
      curated_at: at(-1, 9, 25),
      cross_domain_scenario:
        "零知识证明系统正在与专用加速硬件结合，但当前证据集中在少数工程博客，尚不足以构成稳定领域。",
      recommendation_level: "EXPLORATORY",
      scout_confidence: 0.41,
      scout_rationale: "证据数量不足，且缺少可核验的学术引用。",
      scout_evidence_quotes: [],
      supporting_source_count: 1,
      supporting_sources: [
        { evidence_source_id: "es_zk_1", title: "Accelerating zkVM proving with custom memory hierarchies", url: "https://example.org/zkvm-accel", channel_id: "src_nature_rss", channel_name: "Nature Machine Intelligence RSS 流", published_at: at(-7, 9, 0), fetched_at: at(-6, 9, 0) },
      ],
      origin_domains: [
        { domain_id: "dom-ai-agent", domain_name: "AI Agent 与复合智能系统", scenario: "密码学硬件加速", first_seen_at: at(-7, 9, 0), last_seen_at: at(-1, 9, 0), is_deleted: false },
      ],
      promoted_domain_id: null,
      first_seen_at: at(-7, 9, 0),
      last_seen_at: at(-1, 9, 0),
      last_scouted_at: at(-1, 9, 0),
    },
    {
      id: "cand-edge-inference",
      candidate_name: "端侧推理编排",
      accent_color: "#2B8A3E",
      normalized_key: "端侧推理编排",
      origins: ["SCOUT"],
      origin_session_id: null,
      origin_context: {},
      duplicate_hints: [],
      status: "PENDING_CONFIRMATION",
      judgment_status: "FAILED",
      rejudging: false,
      judgment: {
        judgment_id: "jdg_edge_inference",
        proposal_kind: "DOMAIN",
        origin: "SCOUT",
        status: "FAILED",
        verdict: null,
        reasons: ["信源探测全部失败：连接超时。"],
        validation: {},
        web_verification: {},
        judged_at: at(-1, 14, 0),
      },
      description: null,
      aliases: [],
      scope_includes: [],
      scope_excludes: [],
      keywords: [],
      core_questions: [],
      name_basis: "领域侦察从推理加速与端侧 NPU 调度论文中归纳",
      curator_rationale: null,
      admission: {
        decision: "DOMAIN",
        reasons: [],
        related_domain_id: null,
        related_domain_name: null,
        related_candidate_id: null,
        checked_at: null,
        mode: "DETERMINISTIC_FALLBACK",
        hard_errors: [],
      },
      validation: {
        hard_errors: [],
        charter_errors: [],
        admission_errors: [],
        warnings: [],
        ready: false,
        failure: "信源探测全部失败：连接超时。",
        user_edited_fields: [],
        mode: "LLM",
        checked_at: null,
      },
      source_need: { preferred_adapters: ["ARXIV"], query_hints: ["edge inference", "NPU scheduling"], required_categories: ["OFFICIAL", "CODE", "MEDIA", "COMMUNITY"] },
      source_plan: {
        items: [],
        status: "FAILED",
        rationale: "信源发现任务失败，请稍后重试。",
        checked_at: at(-1, 14, 0),
        error: "探测 https://example.org/edge-inference-feed 超时（重试 2 次）。",
      },
      source_plan_status: "FAILED",
      user_rejected_source_ids: [],
      duplicate_domain_id: null,
      duplicate_candidate_id: null,
      charter_version: 0,
      curated_at: null,
      cross_domain_scenario:
        "推理加速与端侧 NPU 调度出现交叉：如何把云端推理编排能力下沉到资源受限设备。",
      recommendation_level: "MEDIUM",
      scout_confidence: 0.63,
      scout_rationale: "方向有一定新意，但信源可探测性差。",
      scout_evidence_quotes: [
        { source_id: "src_arxiv_ai", quote: "Edge inference orchestration must jointly schedule operators, memory movement, and NPU queue depth." },
      ],
      supporting_source_count: 2,
      supporting_sources: [
        { evidence_source_id: "es_edge_1", title: "Edge inference orchestration for NPUs", url: "https://arxiv.org/abs/2601.05678", channel_id: "src_arxiv_ai", channel_name: "arXiv cs.AI / cs.RO 论文流", published_at: at(-2, 8, 0), fetched_at: at(-1, 9, 0) },
        { evidence_source_id: "es_edge_2", title: "Scheduling operators on heterogeneous NPUs", url: "https://arxiv.org/abs/2601.05679", channel_id: "src_arxiv_ai", channel_name: "arXiv cs.AI / cs.RO 论文流", published_at: at(-5, 8, 0), fetched_at: at(-4, 9, 0) },
      ],
      origin_domains: [
        { domain_id: "dom-ai-agent", domain_name: "AI Agent 与复合智能系统", scenario: "推理部署", first_seen_at: at(-5, 8, 0), last_seen_at: at(-1, 9, 0), is_deleted: false },
      ],
      promoted_domain_id: null,
      first_seen_at: at(-5, 8, 0),
      last_seen_at: at(-1, 9, 0),
      last_scouted_at: at(-1, 9, 0),
    },
    {
      id: "cand-sparse-moe",
      candidate_name: "稀疏专家路由",
      accent_color: "#A61E4D",
      normalized_key: "稀疏专家路由",
      origins: ["CONVERSATION"],
      origin_session_id: "sess_agent_arch",
      origin_context: {},
      duplicate_hints: [],
      status: "PENDING_CONFIRMATION",
      judgment_status: "REJECTED",
      rejudging: false,
      judgment: {
        judgment_id: "jdg_sparse_moe",
        proposal_kind: "DOMAIN",
        origin: "CONVERSATION",
        status: "REJECTED",
        verdict: "EXISTING_DOMAIN",
        reasons: ["与已有领域高度相关", "更像领域内的知识点"],
        validation: {},
        web_verification: {},
        judged_at: at(0, 8, 10),
      },
      description:
        "研究混合专家模型的稀疏路由策略、负载均衡与训练稳定性，关注其与长程推理能力的关系。",
      aliases: ["MoE Routing", "Sparse MoE"],
      scope_includes: ["混合专家", "路由策略", "负载均衡"],
      scope_excludes: ["稠密模型参数扩展"],
      keywords: ["MoE", "routing", "load balancing"],
      core_questions: ["稀疏路由如何影响长程推理的稳定性？"],
      name_basis: "用户对话提案",
      curator_rationale: "已有图谱节点“稀疏专家路由”作为孤岛存在，候选可将其升格为领域。",
      admission: {
        decision: "EXISTING_DOMAIN",
        reasons: ["与已有领域高度相关", "更像领域内的知识点"],
        related_domain_id: "dom-ai-agent",
        related_domain_name: "AI Agent 与复合智能系统",
        related_candidate_id: null,
        checked_at: at(0, 8, 10),
        mode: "LLM",
        hard_errors: [],
      },
      validation: {
        hard_errors: [],
        charter_errors: [],
        admission_errors: [],
        warnings: ["与“AI Agent 与复合智能系统”相关，建议评估是否作为知识点入库。"],
        ready: true,
        user_edited_fields: [],
        mode: "LLM",
        checked_at: at(0, 8, 10),
      },
      source_need: { preferred_adapters: ["ARXIV"], query_hints: ["mixture of experts", "routing"], required_categories: ["OFFICIAL", "CODE", "MEDIA", "COMMUNITY"] },
      source_plan: {
        items: [
          {
            mode: "EXISTING",
            existing_source_id: "src_arxiv_ai",
            suggestion_id: null,
            origin: "USER",
            name: "arXiv cs.AI / cs.RO 论文流",
            adapter_type: "ARXIV",
            endpoint_or_query: "cat:cs.AI OR cat:cs.RO",
            source_category: "ACADEMIC",
            adapter_config: { categories: ["cs.AI", "cs.RO"], max_results: 50, sort_by: "submittedDate" },
            fetch_interval_sec: 21600,
            rationale: "覆盖 MoE 论文。",
            validation_status: "VALID",
            quality_score: 0.86,
            probe_summary: "5 条样本中 3 条命中 MoE。",
            probed_at: at(0, 8, 0),
          },
        ],
        status: "READY",
        rationale: "已有学术信源覆盖。",
        checked_at: at(0, 8, 2),
      },
      source_plan_status: "READY",
      user_rejected_source_ids: [],
      duplicate_domain_id: null,
      duplicate_candidate_id: null,
      charter_version: 1,
      curated_at: at(0, 8, 5),
      cross_domain_scenario:
        "稀疏专家路由与推理时计算扩展共同决定大模型单位算力下的有效推理能力。",
      recommendation_level: "MEDIUM",
      scout_confidence: 0.6,
      scout_rationale: "用户主动提出，但准入判断更接近知识点。",
      scout_evidence_quotes: [],
      supporting_source_count: 2,
      supporting_sources: [
        { evidence_source_id: "es_moe_1", title: "Sparse routing and reasoning stability", url: "https://arxiv.org/abs/2601.06789", channel_id: "src_arxiv_ai", channel_name: "arXiv cs.AI / cs.RO 论文流", published_at: at(-1, 8, 0), fetched_at: at(0, 9, 0) },
        { evidence_source_id: "es_moe_2", title: "Load balancing in mixture-of-experts", url: "https://arxiv.org/abs/2601.06790", channel_id: "src_arxiv_ai", channel_name: "arXiv cs.AI / cs.RO 论文流", published_at: at(-4, 8, 0), fetched_at: at(-3, 9, 0) },
      ],
      origin_domains: [
        { domain_id: "dom-ai-agent", domain_name: "AI Agent 与复合智能系统", scenario: "模型架构", first_seen_at: at(0, 8, 0), last_seen_at: at(0, 8, 0), is_deleted: false },
      ],
      promoted_domain_id: null,
      first_seen_at: at(0, 8, 0),
      last_seen_at: at(0, 8, 0),
      last_scouted_at: null,
    },
  ];

  const candidateSourceRejections = {
    "cand-zk-accelerator": [
      {
        rejection_id: "rej_zk_blog",
        candidate_id: "cand-zk-accelerator",
        source_key: "sugg_zk_blog",
        data_source_id: null,
        source_name: "zkVM 工程博客",
        adapter_type: "RSS_ATOM",
        endpoint_or_query: "https://example.org/zkvm-blog.xml",
        origin: "USER",
        reason: "站点长期停更，不希望继续推荐。",
        created_at: at(-4, 10, 0),
        expires_at: null,
      },
      {
        rejection_id: "rej_zk_forum",
        candidate_id: "cand-zk-accelerator",
        source_key: "sugg_zk_forum",
        data_source_id: null,
        source_name: "ZKP 爱好者论坛",
        adapter_type: "RSS_ATOM",
        endpoint_or_query: "https://forum.example.org/zkp/feed",
        origin: "WORKFLOW",
        reason: "探测命中率低于阈值。",
        created_at: at(-3, 9, 20),
        expires_at: at(27, 9, 20),
      },
    ],
  };

  /* ===================== 6. 候选知识 ===================== */

  const knowledgeCandidates = {
    "dom-ai-agent": {
      domain_id: "dom-ai-agent",
      counts: { entities: 4, relations: 3 },
      items: [
        {
          kind: "ENTITY",
          id: "kc_ent_grpo_norm",
          name: "GRPO 组内归一化",
          entity_type: "TECHNIQUE",
          custom_label: null,
          source_entity_id: null,
          target_entity_id: null,
          source_name: null,
          target_name: null,
          source_status: null,
          target_status: null,
          source_is_existing: false,
          target_is_existing: false,
          anchor_names: ["GRPO (群组相对策略优化)", "DeepSeek-R1"],
          pending_relation_count: 3,
          relation_type: null,
          confidence_score: 0.91,
          evidence_count: 4,
          evidence_quotes: [
            "Group normalization removes the value model and uses relative rewards inside each sampled group.",
          ],
          created_at: at(-1, 10, 0),
        },
        {
          kind: "ENTITY",
          id: "kc_ent_ttc_router",
          name: "推理时路由 (Test-time Routing)",
          entity_type: "CONCEPT",
          custom_label: null,
          source_entity_id: null,
          target_entity_id: null,
          source_name: null,
          target_name: null,
          source_status: null,
          target_status: null,
          source_is_existing: false,
          target_is_existing: false,
          anchor_names: [],
          pending_relation_count: 0,
          relation_type: null,
          confidence_score: 0.83,
          evidence_count: 2,
          evidence_quotes: [
            "Routing among candidate answer paths at inference time improves reliability on hard math tasks.",
          ],
          created_at: at(-1, 10, 5),
        },
        {
          kind: "ENTITY",
          id: "kc_ent_verifier",
          name: "验证器模型 (Verifier)",
          entity_type: "TOOL",
          custom_label: null,
          source_entity_id: null,
          target_entity_id: null,
          source_name: null,
          target_name: null,
          source_status: null,
          target_status: null,
          source_is_existing: false,
          target_is_existing: false,
          anchor_names: ["MATH-500 Benchmark"],
          pending_relation_count: 2,
          relation_type: null,
          confidence_score: 0.88,
          evidence_count: 3,
          evidence_quotes: [
            "A lightweight verifier reranked sampled solutions and improved pass@1 without additional training.",
          ],
          created_at: at(-1, 10, 8),
        },
        {
          kind: "ENTITY",
          id: "kc_ent_budget",
          name: "推理预算调度",
          entity_type: "CUSTOM_ENTITY",
          custom_label: "推理成本控制机制",
          source_entity_id: null,
          target_entity_id: null,
          source_name: null,
          target_name: null,
          source_status: null,
          target_status: null,
          source_is_existing: false,
          target_is_existing: false,
          anchor_names: ["GRPO (群组相对策略优化)"],
          pending_relation_count: 1,
          relation_type: null,
          confidence_score: 0.8,
          evidence_count: 1,
          evidence_quotes: [],
          created_at: at(-1, 10, 12),
        },
        {
          kind: "RELATION",
          id: "kc_rel_1",
          name: null,
          entity_type: null,
          custom_label: null,
          source_entity_id: "ent_multi_agent",
          target_entity_id: "kc_ent_grpo_norm",
          source_name: "多智能体协作拓扑",
          target_name: "GRPO 组内归一化",
          source_status: "VERIFIED",
          target_status: "PENDING_ADMISSION",
          source_is_existing: true,
          target_is_existing: false,
          anchor_names: [],
          pending_relation_count: 0,
          relation_type: "COMBINES_WITH",
          confidence_score: 0.86,
          evidence_count: 2,
          evidence_quotes: [
            "组内归一化被用于多智能体共享奖励的方差缩减。",
          ],
          created_at: at(-1, 11, 0),
        },
        {
          kind: "RELATION",
          id: "kc_rel_2",
          name: null,
          entity_type: null,
          custom_label: null,
          source_entity_id: "kc_ent_ttc_router",
          target_entity_id: "kc_ent_verifier",
          source_name: "推理时路由 (Test-time Routing)",
          target_name: "验证器模型 (Verifier)",
          source_status: "PENDING_ADMISSION",
          target_status: "PENDING_ADMISSION",
          source_is_existing: false,
          target_is_existing: false,
          anchor_names: [],
          pending_relation_count: 0,
          relation_type: "DEPENDS_ON",
          confidence_score: 0.84,
          evidence_count: 2,
          evidence_quotes: [
            "Routing decisions rely on verifier scores to choose among candidate reasoning paths.",
          ],
          created_at: at(-1, 11, 5),
        },
        {
          kind: "RELATION",
          id: "kc_rel_standalone",
          name: null,
          entity_type: null,
          custom_label: null,
          source_entity_id: "ent_grpo",
          target_entity_id: "ent_r1",
          source_name: "GRPO (群组相对策略优化)",
          target_name: "DeepSeek-R1",
          source_status: "VERIFIED",
          target_status: "VERIFIED",
          source_is_existing: true,
          target_is_existing: true,
          anchor_names: [],
          pending_relation_count: 0,
          relation_type: "APPLIES_TO",
          confidence_score: 0.88,
          evidence_count: 1,
          evidence_quotes: [
            "GRPO was applied as the reinforcement learning algorithm in DeepSeek-R1 training.",
          ],
          created_at: at(-1, 11, 10),
        },
      ],
    },
    "dom-embodied": {
      domain_id: "dom-embodied",
      counts: { entities: 1, relations: 1 },
      items: [
        {
          kind: "ENTITY",
          id: "kc_ent_vla_bench",
          name: "VLA 开放场景抓取基准",
          entity_type: "BENCHMARK",
          custom_label: null,
          source_entity_id: null,
          target_entity_id: null,
          source_name: null,
          target_name: null,
          source_status: null,
          target_status: null,
          source_is_existing: false,
          target_is_existing: false,
          anchor_names: ["RoboSuite (机器人仿真基准)"],
          pending_relation_count: 1,
          relation_type: null,
          confidence_score: 0.9,
          evidence_count: 3,
          evidence_quotes: ["Evaluation spans 30 open-world object categories with randomized lighting and clutter."],
          created_at: at(-1, 9, 30),
        },
        {
          kind: "RELATION",
          id: "kc_rel_emb_1",
          name: null,
          entity_type: null,
          custom_label: null,
          source_entity_id: "ent_rt2",
          target_entity_id: "kc_ent_vla_bench",
          source_name: "RT-2 (视觉-语言-动作 VLA)",
          target_name: "VLA 开放场景抓取基准",
          source_status: "VERIFIED",
          target_status: "PENDING_ADMISSION",
          source_is_existing: true,
          target_is_existing: false,
          anchor_names: [],
          pending_relation_count: 0,
          relation_type: "EVALUATED_ON",
          confidence_score: 0.89,
          evidence_count: 2,
          evidence_quotes: ["RT-2 achieves 78% success on the open-world grasping benchmark."],
          created_at: at(-1, 9, 35),
        },
      ],
    },
    "dom-snn": {
      domain_id: "dom-snn",
      counts: { entities: 1, relations: 0 },
      items: [
        {
          kind: "ENTITY",
          id: "kc_ent_event_driven_snn",
          name: "事件驱动 SNN 控制器",
          entity_type: "TECHNIQUE",
          custom_label: null,
          source_entity_id: null,
          target_entity_id: null,
          source_name: null,
          target_name: null,
          source_status: null,
          target_status: null,
          source_is_existing: false,
          target_is_existing: false,
          anchor_names: ["脉冲神经网络 (SNN) 基元", "事件驱动视觉传感器"],
          pending_relation_count: 2,
          relation_type: null,
          confidence_score: 0.87,
          evidence_count: 2,
          evidence_quotes: ["The event-driven controller runs the spiking policy directly on neuromorphic hardware."],
          created_at: at(0, 8, 50),
        },
      ],
    },
  };

  /* 候选知识整合演示数据：状态机、整合预览、证据与判断分组。
   * 这些字段与后端 KnowledgeCandidateOut 对齐，便于原型复刻项级确认流程。 */
  function makeKnowledgePreview(input) {
    return {
      anchors: input.anchors || [],
      proposed_nodes: input.nodes || [],
      proposed_relations: input.relations || [],
      proposed_paths: input.paths || [],
      proposed_replacements: input.replacements || [],
      scope: {},
      model_mode: "deepseek-chat",
      mode: input.mode || "INTEGRATE",
      warnings: input.warnings || [],
      generated_at: input.generated_at || at(0, 8, 52),
    };
  }

  const knowledgeEvidenceSourceByDomain = {
    "dom-ai-agent": {
      title: "DeepSeek-R1: Incentivizing Reasoning Capability in LLMs via Reinforcement Learning",
      url: "https://arxiv.org/abs/2501.12948",
    },
    "dom-embodied": {
      title: "RT-2: Vision-Language-Action Models Transfer Web Knowledge to Robotic Control",
      url: "https://arxiv.org/abs/2307.15818",
    },
    "dom-snn": {
      title: "Intel Labs · Loihi 2 神经形态计算技术概览",
      url: "https://www.intel.com/content/www/us/en/research/neuromorphic-computing.html",
    },
  };

  const knowledgeIntegrationScenarios = {
    kc_ent_grpo_norm: {
      judgment_id: "pj_knowledge_grpo_group",
      trust: "FACT",
      aliases: ["Group Relative Normalization", "组内奖励归一化"],
      custom_definition:
        "在 GRPO 采样组内对奖励做相对归一化，替代 critic 价值模型，并抑制组间奖励尺度漂移。",
      references: [
        {
          title: "DeepSeek-R1 技术报告",
          url: "https://arxiv.org/abs/2501.12948",
          snippet: "Group normalization removes the value model and uses relative rewards inside each sampled group.",
        },
      ],
      integration: {
        status: "READY",
        error_message: null,
        attempts: 1,
        generated_at: at(0, 8, 52),
        preview: makeKnowledgePreview({
          anchors: [
            { id: "ent_grpo", name: "GRPO (群组相对策略优化)", entity_type: "TECHNIQUE", degree: 6, is_root: false },
            { id: "ent_r1", name: "DeepSeek-R1", entity_type: "APPLICATION", degree: 5, is_root: false },
          ],
          nodes: [
            {
              temp_id: "pn_grpo_norm_core",
              name: "组内奖励归一化层",
              entity_type: "TECHNIQUE",
              rationale: "AI 推断：候选机制需要在训练流程中落成一个可复用的归一化层。",
              is_inferred: true,
            },
          ],
          relations: [
            {
              temp_id: "pr_grpo_norm_1",
              source_ref: "ITEM",
              target_ref: "ent_grpo",
              relation_type: "DEPENDS_ON",
              rationale: "候选机制是 GRPO 组内奖励计算的直接组成部分。",
              is_inferred: true,
            },
            {
              temp_id: "pr_grpo_norm_2",
              source_ref: "ITEM",
              target_ref: "pn_grpo_norm_core",
              relation_type: "USES",
              rationale: "候选机制通过归一化层实现。",
              is_inferred: true,
            },
            {
              temp_id: "pr_grpo_norm_3",
              source_ref: "pn_grpo_norm_core",
              target_ref: "ent_r1",
              relation_type: "APPLIES_TO",
              rationale: "归一化层已在 R1 的纯 RL 训练配方中应用。",
              is_inferred: true,
            },
          ],
          generated_at: at(0, 8, 52),
        }),
      },
    },
    kc_ent_ttc_router: {
      judgment_id: "pj_knowledge_router_group",
      trust: "INFERRED",
      aliases: ["Test-time Routing", "推理时路径路由"],
      custom_definition:
        "在推理阶段根据问题难度与验证器反馈，在多个候选推理路径之间动态路由。",
      references: [
        {
          title: "vLLM v0.9.1 Release Notes",
          url: "https://github.com/vllm-project/vllm/releases",
          snippet: "采样编排与验证器回调进入推理服务主路径。",
        },
      ],
      inline_issues: [
        "判断记录提示：证据覆盖推理服务实现，尚未覆盖多路径路由的离线评测。",
      ],
      integration: {
        status: "RUNNING",
        error_message: null,
        attempts: 1,
        generated_at: at(0, 9, 12),
        preview: makeKnowledgePreview({
          anchors: [
            { id: "ent_ttc", name: "推理时计算扩展 (Test-time Compute)", entity_type: "TECHNIQUE", degree: 4, is_root: false },
            { id: "ent_mcts", name: "MCTS (蒙特卡洛树搜索)", entity_type: "CONCEPT", degree: 3, is_root: false },
          ],
          nodes: [
            {
              temp_id: "pn_router_core",
              name: "推理路径路由器",
              entity_type: "TECHNIQUE",
              rationale: "AI 推断：路由策略需要一个独立的路径选择组件。",
              is_inferred: true,
            },
          ],
          relations: [
            {
              temp_id: "pr_router_1",
              source_ref: "ITEM",
              target_ref: "ent_ttc",
              relation_type: "USES",
              rationale: "路由依赖推理时计算预算。",
              is_inferred: true,
            },
            {
              temp_id: "pr_router_2",
              source_ref: "ITEM",
              target_ref: "pn_router_core",
              relation_type: "DEPENDS_ON",
              rationale: "路由能力由路径路由器实现。",
              is_inferred: true,
            },
            {
              temp_id: "pr_router_3",
              source_ref: "pn_router_core",
              target_ref: "ent_mcts",
              relation_type: "USES",
              rationale: "路由器在树搜索候选路径上做选择。",
              is_inferred: true,
            },
          ],
          generated_at: at(0, 9, 12),
        }),
      },
    },
    kc_ent_verifier: {
      judgment_id: "pj_knowledge_router_group",
      trust: "INFERRED",
      aliases: ["Verifier Model", "验证器重排"],
      custom_definition:
        "对采样得到的候选答案进行轻量打分与重排，在不增加训练的前提下提升 pass@1。",
      integration: {
        status: "READY",
        error_message: null,
        attempts: 1,
        generated_at: at(0, 8, 56),
        preview: makeKnowledgePreview({
          anchors: [
            { id: "ent_math500", name: "MATH-500 Benchmark", entity_type: "BENCHMARK", degree: 2, is_root: false },
            { id: "ent_ttc", name: "推理时计算扩展 (Test-time Compute)", entity_type: "TECHNIQUE", degree: 4, is_root: false },
            { id: "ent_mcts", name: "MCTS (蒙特卡洛树搜索)", entity_type: "CONCEPT", degree: 3, is_root: false },
          ],
          nodes: [
            {
              temp_id: "pn_verifier_pool",
              name: "验证器重排池",
              entity_type: "TOOL",
              rationale: "AI 推断：验证器需要一个候选答案重排池来承载打分结果。",
              is_inferred: true,
            },
          ],
          relations: [
            {
              temp_id: "pr_verifier_1",
              source_ref: "ITEM",
              target_ref: "ent_math500",
              relation_type: "EVALUATED_ON",
              rationale: "验证器在 MATH-500 上验证。",
              is_inferred: false,
            },
            {
              temp_id: "pr_verifier_2",
              source_ref: "ITEM",
              target_ref: "pn_verifier_pool",
              relation_type: "USES",
              rationale: "验证器通过重排池输出最终答案。",
              is_inferred: true,
            },
            {
              temp_id: "pr_verifier_3",
              source_ref: "pn_verifier_pool",
              target_ref: "ent_ttc",
              relation_type: "OPTIMIZES",
              rationale: "重排池降低无效采样预算。",
              is_inferred: true,
            },
          ],
          paths: [
            {
              temp_id: "pp_verifier_1",
              steps: [
                {
                  source_ref: "ent_ttc",
                  target_ref: "ent_mcts",
                  relation_type: "USES",
                  source_id: "ent_ttc",
                  target_id: "ent_mcts",
                  source_name: "推理时计算扩展 (Test-time Compute)",
                  target_name: "MCTS (蒙特卡洛树搜索)",
                  rationale: "推理时扩展通过树搜索组织候选路径。",
                },
              ],
              rationale: "AI 推断：验证器重排与树搜索共同构成推理时闭环。",
              is_inferred: true,
            },
          ],
          generated_at: at(0, 8, 56),
        }),
      },
    },
    kc_ent_budget: {
      judgment_id: "pj_knowledge_budget",
      trust: "INFERRED",
      aliases: ["Inference Budget Scheduler"],
      custom_definition:
        "按问题难度、验证器置信度与延迟目标动态分配采样与验证预算。",
      inline_issues: [
        "整合服务在 120 秒内未返回，已自动停止本次尝试。",
      ],
      integration: {
        status: "FAILED",
        error_message: "整合服务连续 2 次超时，未生成连接方案。",
        attempts: 2,
        generated_at: null,
        preview: makeKnowledgePreview({
          anchors: [
            { id: "ent_grpo", name: "GRPO (群组相对策略优化)", entity_type: "TECHNIQUE", degree: 6, is_root: false },
          ],
          nodes: [
            {
              temp_id: "pn_budget_scheduler",
              name: "推理预算调度器",
              entity_type: "TOOL",
              rationale: "AI 推断：预算策略需要一个可观测的调度器组件。",
              is_inferred: true,
            },
          ],
          relations: [
            {
              temp_id: "pr_budget_1",
              source_ref: "ITEM",
              target_ref: "ent_grpo",
              relation_type: "USES",
              rationale: "调度器复用组内采样预算。",
              is_inferred: true,
            },
            {
              temp_id: "pr_budget_2",
              source_ref: "pn_budget_scheduler",
              target_ref: "ITEM",
              relation_type: "APPLIES_TO",
              rationale: "调度器为候选机制提供预算控制。",
              is_inferred: true,
            },
          ],
          generated_at: at(0, 9, 4),
        }),
      },
    },
    kc_rel_1: {
      judgment_id: "pj_knowledge_grpo_group",
      trust: "FACT",
      custom_definition:
        "多智能体共享奖励场景中，组内归一化用于降低奖励方差。",
      integration: {
        status: "READY",
        error_message: null,
        attempts: 1,
        generated_at: at(0, 8, 58),
        preview: makeKnowledgePreview({
          anchors: [
            { id: "ent_multi_agent", name: "多智能体协作拓扑", entity_type: "CONCEPT", degree: 3, is_root: false },
            { id: "ent_grpo", name: "GRPO (群组相对策略优化)", entity_type: "TECHNIQUE", degree: 6, is_root: false },
          ],
          nodes: [
            {
              temp_id: "pn_shared_reward",
              name: "共享奖励方差缩减",
              entity_type: "CONCEPT",
              rationale: "AI 推断：关系需要落成一个可复用的共享奖励处理环节。",
              is_inferred: true,
            },
          ],
          relations: [
            {
              temp_id: "pr_rel_grpo_1",
              source_ref: "pn_shared_reward",
              target_ref: "ent_grpo",
              relation_type: "DEPENDS_ON",
              rationale: "方差缩减依赖组内相对奖励。",
              is_inferred: true,
            },
            {
              temp_id: "pr_rel_grpo_2",
              source_ref: "ent_multi_agent",
              target_ref: "pn_shared_reward",
              relation_type: "USES",
              rationale: "多智能体共享奖励采用该缩减环节。",
              is_inferred: true,
            },
          ],
          generated_at: at(0, 8, 58),
        }),
      },
    },
    kc_rel_2: {
      judgment_id: "pj_knowledge_router_group",
      trust: "FACT",
      custom_definition:
        "路由决策依赖验证器分数在候选推理路径之间做选择。",
      integration: {
        status: "READY",
        error_message: null,
        attempts: 1,
        generated_at: at(0, 9, 0),
        preview: makeKnowledgePreview({
          mode: "ORPHAN_ONLY",
          warnings: ["关系两端均为待确认新增节点，已标记为仅新增孤岛。"],
          generated_at: at(0, 9, 0),
        }),
      },
    },
    kc_rel_standalone: {
      judgment_id: "pj_knowledge_grpo_apply",
      trust: "FACT",
      custom_definition:
        "GRPO 作为 DeepSeek-R1 的强化学习训练算法，直接应用于其训练流程。",
      integration: {
        status: "READY",
        error_message: null,
        attempts: 1,
        generated_at: at(0, 9, 6),
        preview: makeKnowledgePreview({
          anchors: [
            { id: "ent_grpo", name: "GRPO (群组相对策略优化)", entity_type: "TECHNIQUE", degree: 6, is_root: false },
            { id: "ent_r1", name: "DeepSeek-R1", entity_type: "APPLICATION", degree: 5, is_root: false },
          ],
          warnings: ["直接关系仍然更准确，未给出替代路径。"],
          generated_at: at(0, 9, 6),
        }),
      },
    },
    kc_ent_vla_bench: {
      judgment_id: "pj_knowledge_vla_group",
      trust: "FACT",
      aliases: ["VLA Open-world Grasping Benchmark"],
      custom_definition:
        "覆盖 30 类开放场景物体的抓取成功率评测基准，包含随机光照与杂物干扰。",
      references: [
        {
          title: "RT-2 论文",
          url: "https://arxiv.org/abs/2307.15818",
          snippet: "Evaluation spans 30 open-world object categories with randomized lighting and clutter.",
        },
      ],
      integration: {
        status: "READY",
        error_message: null,
        attempts: 1,
        generated_at: at(0, 9, 2),
        preview: makeKnowledgePreview({
          anchors: [
            { id: "ent_rt2", name: "RT-2 (视觉-语言-动作 VLA)", entity_type: "APPLICATION", degree: 5, is_root: false },
            { id: "ent_robosuite", name: "RoboSuite (机器人仿真基准)", entity_type: "BENCHMARK", degree: 2, is_root: false },
          ],
          nodes: [
            {
              temp_id: "pn_open_eval",
              name: "开放场景抓取评测协议",
              entity_type: "BENCHMARK",
              rationale: "AI 推断：开放场景评测需要独立的协议节点承接实验配置。",
              is_inferred: true,
            },
          ],
          relations: [
            {
              temp_id: "pr_vla_1",
              source_ref: "ITEM",
              target_ref: "pn_open_eval",
              relation_type: "EVALUATED_ON",
              rationale: "候选基准定义开放场景评测协议。",
              is_inferred: false,
            },
            {
              temp_id: "pr_vla_2",
              source_ref: "ent_rt2",
              target_ref: "ITEM",
              relation_type: "EVALUATED_ON",
              rationale: "RT-2 在候选基准上评测。",
              is_inferred: false,
            },
            {
              temp_id: "pr_vla_3",
              source_ref: "pn_open_eval",
              target_ref: "ent_robosuite",
              relation_type: "PART_OF",
              rationale: "开放场景协议复用 RoboSuite 的仿真能力。",
              is_inferred: true,
            },
          ],
          paths: [
            {
              temp_id: "pp_vla_1",
              steps: [
                {
                  source_ref: "ent_rt2",
                  target_ref: "ent_robosuite",
                  relation_type: "EVALUATED_ON",
                  source_id: "ent_rt2",
                  target_id: "ent_robosuite",
                  source_name: "RT-2 (视觉-语言-动作 VLA)",
                  target_name: "RoboSuite (机器人仿真基准)",
                  rationale: "RT-2 已有 RoboSuite 评测记录。",
                },
              ],
              rationale: "AI 推断：候选基准可作为 RT-2 既有仿真评测的开放场景延伸。",
              is_inferred: true,
            },
          ],
          replacements: [
            {
              temp_id: "pr_replace_diffusion",
              relation_id: "rel_emb_5",
              replacement_steps: [
                {
                  source_ref: "ent_diffusion",
                  target_ref: "ent_sim2real",
                  relation_type: "USES",
                  source_id: "ent_diffusion",
                  target_id: "ent_sim2real",
                  source_name: "Diffusion Policy (动作策略)",
                  target_name: "Sim-to-Real 动力学泛化",
                  rationale: "用显式迁移环节替代过强直连。",
                },
                {
                  source_ref: "ent_sim2real",
                  target_ref: "ent_unitree",
                  relation_type: "APPLIES_TO",
                  source_id: "ent_sim2real",
                  target_id: "ent_unitree",
                  source_name: "Sim-to-Real 动力学泛化",
                  target_name: "Unitree B2 (工业级四足平台)",
                  rationale: "迁移能力最终作用于四足平台。",
                },
              ],
              rationale: "AI 推断：两跳显式路径比原始直连边更可解释。",
              is_inferred: true,
            },
          ],
          generated_at: at(0, 9, 2),
        }),
      },
    },
    kc_rel_emb_1: {
      judgment_id: "pj_knowledge_vla_group",
      trust: "FACT",
      custom_definition:
        "RT-2 在开放场景抓取基准上的评测结果，成功率 78%。",
      integration: {
        status: "READY",
        error_message: null,
        attempts: 1,
        generated_at: at(0, 9, 4),
        preview: makeKnowledgePreview({
          anchors: [
            { id: "ent_rt2", name: "RT-2 (视觉-语言-动作 VLA)", entity_type: "APPLICATION", degree: 5, is_root: false },
            { id: "ent_robosuite", name: "RoboSuite (机器人仿真基准)", entity_type: "BENCHMARK", degree: 2, is_root: false },
          ],
          nodes: [
            {
              temp_id: "pn_grasp_success",
              name: "开放场景抓取成功率",
              entity_type: "BENCHMARK",
              rationale: "AI 推断：评测关系需要一个可复用的指标节点。",
              is_inferred: true,
            },
          ],
          relations: [
            {
              temp_id: "pr_emb_rel_1",
              source_ref: "ent_rt2",
              target_ref: "pn_grasp_success",
              relation_type: "EVALUATED_ON",
              rationale: "RT-2 在开放场景抓取成功率上评测。",
              is_inferred: false,
            },
            {
              temp_id: "pr_emb_rel_2",
              source_ref: "pn_grasp_success",
              target_ref: "ent_robosuite",
              relation_type: "PART_OF",
              rationale: "成功率指标隶属于 RoboSuite 评测体系。",
              is_inferred: true,
            },
          ],
          generated_at: at(0, 9, 4),
        }),
      },
    },
    kc_ent_event_driven_snn: {
      judgment_id: "pj_knowledge_snn_group",
      trust: "FACT",
      aliases: ["Event-driven SNN Controller"],
      custom_definition:
        "直接在神经形态硬件上运行脉冲策略的事件驱动控制器，控制延迟较传统方案下降 38%。",
      references: [
        {
          title: "Loihi 2 技术概览",
          url: "https://www.intel.com/content/www/us/en/research/neuromorphic-computing.html",
          snippet: "Event-driven spiking controllers run directly on neuromorphic hardware.",
        },
      ],
      integration: {
        status: "READY",
        error_message: null,
        attempts: 1,
        generated_at: at(0, 8, 54),
        preview: makeKnowledgePreview({
          anchors: [
            { id: "ent_snn", name: "脉冲神经网络 (SNN) 基元", entity_type: "CONCEPT", degree: 4, is_root: false },
            { id: "ent_event_vision", name: "事件驱动视觉传感器", entity_type: "TOOL", degree: 2, is_root: false },
            { id: "ent_loihi", name: "Loihi 2 神经形态芯片", entity_type: "CUSTOM_ENTITY", degree: 2, is_root: false },
          ],
          nodes: [
            {
              temp_id: "pn_closed_loop",
              name: "事件驱动闭环控制器",
              entity_type: "TECHNIQUE",
              rationale: "AI 推断：控制器需要独立的闭环执行组件。",
              is_inferred: true,
            },
          ],
          relations: [
            {
              temp_id: "pr_snn_1",
              source_ref: "ITEM",
              target_ref: "ent_snn",
              relation_type: "DEPENDS_ON",
              rationale: "控制器基于 SNN 基元实现。",
              is_inferred: false,
            },
            {
              temp_id: "pr_snn_2",
              source_ref: "ITEM",
              target_ref: "pn_closed_loop",
              relation_type: "USES",
              rationale: "控制器通过闭环组件执行策略。",
              is_inferred: true,
            },
            {
              temp_id: "pr_snn_3",
              source_ref: "pn_closed_loop",
              target_ref: "ent_loihi",
              relation_type: "APPLIES_TO",
              rationale: "闭环控制器部署在 Loihi 2 上。",
              is_inferred: true,
            },
          ],
          paths: [
            {
              temp_id: "pp_snn_1",
              steps: [
                {
                  source_ref: "ent_snn",
                  target_ref: "ent_event_vision",
                  relation_type: "DEPENDS_ON",
                  source_id: "ent_snn",
                  target_id: "ent_event_vision",
                  source_name: "脉冲神经网络 (SNN) 基元",
                  target_name: "事件驱动视觉传感器",
                  rationale: "SNN 基元依赖事件视觉输入。",
                },
              ],
              rationale: "AI 推断：事件视觉是闭环控制器的上游输入。",
              is_inferred: true,
            },
          ],
          generated_at: at(0, 8, 54),
        }),
      },
    },
  };

  Object.keys(knowledgeCandidates).forEach((domainId) => {
    const group = knowledgeCandidates[domainId];
    const domain = domains.find((item) => item.id === domainId) || null;
    group.items.forEach((item) => {
      const scenario = knowledgeIntegrationScenarios[item.id] || {};
      const evidenceSource = knowledgeEvidenceSourceByDomain[domainId] || null;
      item.domain_id = domainId;
      item.domain_name = domain ? domain.name : null;
      item.trust = scenario.trust || ((item.evidence_quotes || []).length > 0 ? "FACT" : "INFERRED");
      item.is_inferred = item.trust === "INFERRED";
      item.judgment_id = scenario.judgment_id || null;
      item.aliases = scenario.aliases || [];
      item.custom_definition = scenario.custom_definition || null;
      item.evidence_links = (item.evidence_quotes || []).map((quote) => ({
        quote,
        source_title: evidenceSource ? evidenceSource.title : "信源",
        source_url: evidenceSource ? evidenceSource.url : null,
      }));
      item.references = scenario.references || [];
      item.inline_issues = scenario.inline_issues || [];
      item.integration =
        scenario.integration || {
          status: "NOT_STARTED",
          preview: null,
          error_message: null,
          attempts: 0,
          generated_at: null,
        };
    });
    group.counts = {
      entities: group.items.filter((item) => item.kind === "ENTITY").length,
      relations: group.items.filter((item) => item.kind === "RELATION").length,
    };
    if (domain) {
      domain.pending_admission_entity_count = group.counts.entities;
      domain.pending_admission_relation_count = group.counts.relations;
    }
  });

  /* ===================== 7. 每日简报 ===================== */

  const citationIndex = {
    S1: { label: "DeepSeek-R1 技术报告", kind: "信源 · arXiv", url: "https://arxiv.org/abs/2501.12948", secondary: "arXiv:2501.12948" },
    S2: { label: "vLLM v0.9.1 Release", kind: "信源 · GitHub", url: "https://github.com/vllm-project/vllm/releases", secondary: "vllm-project/vllm" },
    S3: { label: "候选：端侧推理编排", kind: "候选领域", url: null, secondary: "候选领域" },
    S4: { label: "候选知识 · 3 项待确认", kind: "待确认知识", url: null, secondary: "AI Agent 与复合智能系统" },
    S5: { label: "图谱补全 · 推断", kind: "AI 推断", url: null, secondary: "2 条推断关系" },
    S6: { label: "Nature MI · 推理时扩展", kind: "信源 · RSS", url: "https://www.nature.com/natmachintell.rss", secondary: "Nature Machine Intelligence" },
    S7: { label: "OpenAI News", kind: "信源 · 网页监控", url: "https://openai.com/news/", secondary: "网页监控" },
    S8: { label: "信源管理 · 审计", kind: "信源事件", url: null, secondary: "绑定 / 暂停 / 退役" },
    S9: { label: "The Information · 推理编排融资", kind: "信源 · 媒体", url: "https://www.theinformation.com/", secondary: "The Information" },
  };

  const liveBriefing = {
    briefing_id: "brf_ai_live",
    domain_id: "dom-ai-agent",
    domain_name: "AI Agent 与复合智能系统",
    briefing_date: TODAY,
    period_start: at(0, 0, 0),
    period_end: at(0, 9, 30),
    status: "LIVE",
    title: `AI Agent 与复合智能系统 · ${TODAY} 每日简报`,
    digest: [
      { entry_id: "be_3", text: "GRPO 的组内归一化机制被独立复现，长思维链自检验行为在 MATH-500 上得到验证。", domain_id: "dom-ai-agent", evidence_count: 5 },
      { entry_id: "be_4", text: "vLLM 新版引入推理时采样编排与验证器回调，端到端解码延迟下降 22%。", domain_id: "dom-ai-agent", evidence_count: 3 },
      { entry_id: "be_5", text: "候选领域「端侧推理编排」新增：推理加速与端侧 NPU 调度出现稳定交叉。", domain_id: "dom-ai-agent", evidence_count: 2 },
    ],
    entry_count: 9,
    created_at: at(0, 0, 3),
    updated_at: at(0, 9, 28),
    digest_updated_at: at(0, 9, 28),
    closed_at: null,
    news_scan: {
      title: "最新扫描资讯",
      summary: "过去 24 小时扫描 26 条资讯，以下 2 条与领域相关但尚未完成事实核验。",
      factuality: "UNVERIFIED",
      items: [
        {
          text: "某推理加速初创公司发布面向 Agent 工作负载的推理编排层，声称可把多步工具调用延迟降低 35%。",
          citation: "S9",
          entry_id: "be_1",
          kind: "NEWS",
          factuality: "UNVERIFIED",
          occurred_at: at(0, 8, 40),
        },
        {
          text: "OpenAI 新闻页更新了一篇关于推理模型评测方法的工程博客，尚未被独立来源交叉验证。",
          citation: "S7",
          entry_id: "be_2",
          kind: "NEWS",
          factuality: "UNVERIFIED",
          occurred_at: at(0, 8, 10),
        },
      ],
      citations: ["S9", "S7"],
    },
    core_progress: {
      title: "核心进展（已验证事实）",
      summary: "两条已绑定原文证据的进展进入本期简报。",
      factuality: "VERIFIED",
      items: [
        {
          text: "DeepSeek-R1 在 MATH-500 达到 97.3%，且仅依靠 GRPO 即可涌现长思维链与自检验搜索行为。",
          citation: "S1",
          entry_id: "be_3",
          kind: "VERIFIED_FACT",
          factuality: "VERIFIED",
          occurred_at: null,
        },
        {
          text: "vLLM v0.9.1 新增推理时采样编排接口，官方基准显示 70B 模型端到端解码延迟下降 22%。",
          citation: "S2",
          entry_id: "be_4",
          kind: "VERIFIED_FACT",
          factuality: "VERIFIED",
          occurred_at: at(0, 7, 55),
        },
      ],
      citations: ["S1", "S2"],
    },
    cross_domain: {
      title: "跨界候选",
      summary: "候选领域新增一条与端侧推理相关的跨域方向。",
      factuality: "CANDIDATE",
      items: [
        {
          text: "候选领域「端侧推理编排」新增：推理加速与端侧 NPU 调度出现稳定交叉，但在本领域内仍属边缘方向。",
          citation: "S3",
          entry_id: "be_5",
          kind: "CANDIDATE",
          factuality: "CANDIDATE",
          occurred_at: at(0, 8, 20),
        },
      ],
      citations: ["S3"],
    },
    optional_commentary: {
      title: "解读",
      summary:
        "本期最值得关注的变化不是单点性能，而是“训练—推理—验证”三个环节开始共享同一套采样与评审接口；这意味着推理编排层可能成为下一阶段的基础设施竞争点。",
      factuality: "INTERPRETATION",
      items: [],
      citations: [],
    },
    entries: [
      { entry_id: "be_1", seq: 1, kind: "NEWS", factuality: "UNVERIFIED", title: "推理编排层融资消息", text: "某推理加速初创公司发布面向 Agent 工作负载的推理编排层，声称可把多步工具调用延迟降低 35%（未验证）。", citation: "S9", target_type: null, target_id: null, occurred_at: at(0, 8, 40), created_at: at(0, 8, 41), status: "ACTIVE", generated_by_model: null, resonance_count: 3, resonance_level: "CORE", payload: { source_kind: "媒体", published_at: at(0, 8, 40) } },
      { entry_id: "be_2", seq: 2, kind: "NEWS", factuality: "UNVERIFIED", title: "OpenAI 工程博客", text: "OpenAI 新闻页更新推理模型评测方法博客，尚未被独立来源交叉验证。", citation: "S7", target_type: null, target_id: null, occurred_at: at(0, 8, 10), created_at: at(0, 8, 11), status: "ACTIVE", generated_by_model: null, resonance_count: 1, resonance_level: "NORMAL", payload: { source_kind: "官方博客", published_at: at(0, 8, 10) } },
      { entry_id: "be_3", seq: 3, kind: "VERIFIED_FACT", factuality: "VERIFIED", title: "R1 推理能力", text: "DeepSeek-R1 在 MATH-500 达到 97.3%，GRPO 纯 RL 训练涌现自检验行为。", citation: "S1", target_type: "ENTITY", target_id: "ent_r1", occurred_at: null, created_at: at(0, 8, 30), status: "ACTIVE", generated_by_model: null, resonance_count: 2, resonance_level: "WATCH", payload: { evidence_count: 5 } },
      { entry_id: "be_4", seq: 4, kind: "VERIFIED_FACT", factuality: "VERIFIED", title: "vLLM 0.9.1", text: "vLLM v0.9.1 新增推理时采样编排接口，官方基准显示端到端解码延迟下降 22%。", citation: "S2", target_type: "ENTITY", target_id: "ent_ttc", occurred_at: at(0, 7, 55), created_at: at(0, 8, 0), status: "ACTIVE", generated_by_model: null, resonance_count: 2, resonance_level: "WATCH", payload: { evidence_count: 3, release_level: "MINOR" } },
      { entry_id: "be_5", seq: 5, kind: "CANDIDATE", factuality: "CANDIDATE", title: "端侧推理编排新增候选", text: "新增候选领域「端侧推理编排」。", citation: "S3", target_type: "CANDIDATE", target_id: "cand-edge-inference", occurred_at: at(0, 8, 20), created_at: at(0, 8, 21), status: "ACTIVE", generated_by_model: null, payload: { recommendation_level: "B", scenario: "推理加速与端侧 NPU 调度的交叉方向", rationale: "两条独立信源显示端侧推理编排需求上升，且与现有推理优化方向相邻。", supporting_source_count: 2 } },
      { entry_id: "be_6", seq: 6, kind: "PENDING", factuality: "PENDING", title: "候选知识新增", text: "候选知识新增 3 项待确认知识，等待用户确认。", citation: "S4", target_type: null, target_id: null, occurred_at: at(0, 9, 5), created_at: at(0, 9, 6), status: "ACTIVE", generated_by_model: null, payload: {} },
      { entry_id: "be_7", seq: 7, kind: "SYSTEM", factuality: "AUTOMATION", title: "信源审计", text: "信源管理暂停 Semantic Scholar 检索信源。", citation: "S8", target_type: "SOURCE", target_id: "src_s2_agents", occurred_at: at(0, 8, 25), created_at: at(0, 8, 26), status: "ACTIVE", generated_by_model: null, payload: {} },
      { entry_id: "be_8", seq: 8, kind: "AI_INFERRED", factuality: "AI_INFERRED", title: "推断关系", text: "图谱补全推断：推理时计算扩展采用 MCTS 采样策略。", citation: "S5", target_type: "RELATION", target_id: "rel_ai_9", occurred_at: at(0, 9, 15), created_at: at(0, 9, 16), status: "ACTIVE", generated_by_model: "deepseek-chat", payload: {} },
      { entry_id: "be_9", seq: 9, kind: "PENDING", factuality: "PENDING", title: "候选知识已确认", text: "候选知识「GRPO 组内归一化」已确认并写入图谱。", citation: "S4", target_type: "ENTITY", target_id: "ent_grpo", occurred_at: at(0, 9, 10), created_at: at(0, 9, 11), status: "SUPERSEDED", generated_by_model: null, payload: {} },
    ],
    next_seq: 10,
    has_more: false,
    citation_index: citationIndex,
    meta: {
      domain_id: "dom-ai-agent",
      domain_name: "AI Agent 与复合智能系统",
      briefing_date: TODAY,
      period_start: at(0, 0, 0),
      period_end: at(0, 9, 30),
      generated_by_model: null,
      counts: { news: 2, verified: 2, candidates: 1, pending: 1, inferred: 1, system: 1 },
      has_changes: true,
      previous_briefing_id: "brf_ai_prev_1",
      guardrails: [],
    },
    generated_by_model: null,
    opened_by: "EVENT_STREAM",
    trigger_source: "AUTO",
  };

  function copyBriefing(source, overrides) {
    const copy = deepClone(source);
    Object.assign(copy, overrides);
    copy.title = `${copy.domain_name} · ${copy.briefing_date} 每日简报`;
    copy.period_start = at(overrides.dayOffset || -1, 0, 0);
    copy.period_end = at(overrides.dayOffset || -1, 23, 59);
    delete copy.dayOffset;
    copy.meta = Object.assign({}, copy.meta, {
      domain_name: copy.domain_name,
      briefing_date: copy.briefing_date,
      period_start: copy.period_start,
      period_end: copy.period_end,
      previous_briefing_id: copy.meta.previous_briefing_id || null,
    });
    if (copy.status === "CLOSED") {
      copy.digest_updated_at = copy.updated_at;
      copy.closed_at = at(overrides.dayOffset || -1, 23, 59);
    }
    copy.entry_count = copy.entries.length;
    return copy;
  }

  const closedBriefing1 = copyBriefing(liveBriefing, {
    briefing_id: "brf_ai_prev_1",
    briefing_date: YESTERDAY,
    dayOffset: -1,
    status: "CLOSED",
    updated_at: at(-1, 23, 58),
    digest: [
      { entry_id: "be_h1", text: "MCTS 与推理时采样结合的工程实现被复现，树宽与验证器质量成为关键变量。", domain_id: "dom-ai-agent", evidence_count: 4 },
      { entry_id: "be_h2", text: "端侧推理编排候选获得第二个独立信源支持，推荐级别升至 WATCH。", domain_id: "dom-ai-agent", evidence_count: 1 },
    ],
    entries: [
      ...liveBriefing.entries.slice(0, 5),
      { entry_id: "be_prev1_pending", seq: 6, kind: "PENDING", factuality: "PENDING", title: "候选知识待确认", text: "候选知识新增“多智能体路由回退”等 2 项待确认知识。", citation: "S4", target_type: "ENTITY", target_id: "ent_router_fallback", occurred_at: at(-1, 19, 20), created_at: at(-1, 19, 21), status: "ACTIVE", generated_by_model: null, payload: {} },
      { entry_id: "be_prev1_system", seq: 7, kind: "SYSTEM", factuality: "AUTOMATION", title: "信源审计完成", text: "信源管理完成本轮审计：2 个信源继续绑定，1 个信源暂停。", citation: "S8", target_type: "SOURCE_EVENT", target_id: "src_event_audit_1", occurred_at: at(-1, 15, 10), created_at: at(-1, 15, 11), status: "ACTIVE", generated_by_model: null, payload: {} },
    ],
    next_seq: 8,
  });

  const closedBriefing2 = copyBriefing(liveBriefing, {
    briefing_id: "brf_ai_prev_2",
    briefing_date: TWO_DAYS_AGO,
    dayOffset: -2,
    status: "CLOSED",
    updated_at: at(-2, 23, 55),
    digest: [
      { entry_id: "be_h3", text: "多智能体协作拓扑在工具调用评测上超越单 Agent 基线 8 个百分点。", domain_id: "dom-ai-agent", evidence_count: 3 },
    ],
    entries: [
      ...liveBriefing.entries.slice(0, 3),
      { entry_id: "be_prev2_inferred", seq: 4, kind: "AI_INFERRED", factuality: "AI_INFERRED", title: "推断关系", text: "图谱补全推断：端侧推理编排依赖 NPU 调度器。", citation: "S5", target_type: "RELATION", target_id: "rel_edge_npu", occurred_at: at(-2, 20, 5), created_at: at(-2, 20, 6), status: "ACTIVE", generated_by_model: "deepseek-chat", payload: {} },
      { entry_id: "be_prev2_job", seq: 5, kind: "SYSTEM", factuality: "AUTOMATION", title: "后台任务完成", text: "知识抽取任务完成：新增 12 条候选知识，失败 1 条。", citation: "S8", target_type: "JOB", target_id: "job_extract_prev2", occurred_at: at(-2, 18, 40), created_at: at(-2, 18, 41), status: "ACTIVE", generated_by_model: null, payload: {} },
    ],
    next_seq: 6,
  });

  const closedBriefing3 = copyBriefing(liveBriefing, {
    briefing_id: "brf_ai_prev_3",
    briefing_date: THREE_DAYS_AGO,
    dayOffset: -3,
    status: "CLOSED",
    updated_at: at(-3, 23, 50),
    digest: [
      { entry_id: "be_h4", text: "稀疏专家路由的负载均衡策略出现新变体，与推理稳定性关系尚待验证。", domain_id: "dom-ai-agent", evidence_count: 2 },
    ],
    entries: [
      ...liveBriefing.entries.slice(0, 2),
      { entry_id: "be_prev3_pending", seq: 3, kind: "PENDING", factuality: "PENDING", title: null, text: "候选知识“稀疏专家路由约束”进入待确认队列。", citation: "S4", target_type: null, target_id: null, occurred_at: at(-3, 16, 25), created_at: at(-3, 16, 26), status: "ACTIVE", generated_by_model: null, payload: {} },
    ],
    next_seq: 4,
  });

  const historicalBriefing1 = copyBriefing(liveBriefing, {
    briefing_id: "brf_ai_hist_1",
    briefing_date: localDate(-12),
    dayOffset: -12,
    status: "CLOSED",
    updated_at: at(-12, 23, 50),
    digest: [
      { entry_id: "be_hist1_news", text: "推理缓存分层策略在长上下文评测中降低首 token 延迟。", domain_id: "dom-ai-agent", evidence_count: 2 },
    ],
    entries: [
      { entry_id: "be_hist1_news", seq: 1, kind: "NEWS", factuality: "UNVERIFIED", title: "推理缓存分层", text: "新方案将 KV 缓存按会话阶段分层，长上下文首 token 延迟下降约 18%（未验证）。", citation: "S9", target_type: null, target_id: null, occurred_at: at(-12, 9, 30), created_at: at(-12, 9, 31), status: "ACTIVE", generated_by_model: null, payload: {} },
      { entry_id: "be_hist1_source", seq: 2, kind: "SYSTEM", factuality: "AUTOMATION", title: "信源绑定完成", text: "信源管理为领域新增 2 个 arXiv 检索信源，并完成首次抓取。", citation: "S9", target_type: "SOURCE_EVENT", target_id: "src_event_hist_1", occurred_at: at(-12, 10, 15), created_at: at(-12, 10, 16), status: "ACTIVE", generated_by_model: null, payload: {} },
      { entry_id: "be_hist1_pending", seq: 3, kind: "PENDING", factuality: "PENDING", title: "候选知识待确认", text: "候选知识新增“推理缓存分层”等 3 项待确认知识。", citation: "S4", target_type: "ENTITY", target_id: "ent_kv_cache_tier", occurred_at: at(-12, 11, 5), created_at: at(-12, 11, 6), status: "ACTIVE", generated_by_model: null, payload: {} },
      { entry_id: "be_hist1_inferred", seq: 4, kind: "AI_INFERRED", factuality: "AI_INFERRED", title: "推断实体", text: "图谱补全推断：分层缓存依赖 KV 页迁移机制。", citation: "S5", target_type: "ENTITY", target_id: "ent_kv_page", occurred_at: at(-12, 14, 40), created_at: at(-12, 14, 41), status: "ACTIVE", generated_by_model: "deepseek-chat", payload: {} },
    ],
    next_seq: 5,
    meta: {
      ...liveBriefing.meta,
      domain_id: "dom-ai-agent",
      domain_name: "AI Agent 与复合智能系统",
      briefing_date: localDate(-12),
      counts: { news: 1, verified: 0, candidates: 0, pending: 1, inferred: 1, system: 1 },
      previous_briefing_id: "brf_ai_prev_3",
    },
  });

  const historicalBriefing2 = copyBriefing(liveBriefing, {
    briefing_id: "brf_ai_hist_2",
    briefing_date: localDate(-45),
    dayOffset: -45,
    status: "CLOSED",
    updated_at: at(-45, 23, 45),
    digest: [
      { entry_id: "be_hist2_news", text: "图编译与算子融合在端侧 Agent 推理中减少 27% 内存占用。", domain_id: "dom-ai-agent", evidence_count: 3 },
    ],
    entries: [
      { entry_id: "be_hist2_news", seq: 1, kind: "NEWS", factuality: "UNVERIFIED", title: "端侧图编译进展", text: "图编译与算子融合在端侧 Agent 推理中减少约 27% 内存占用（未验证）。", citation: "S9", target_type: null, target_id: null, occurred_at: at(-45, 10, 0), created_at: at(-45, 10, 1), status: "ACTIVE", generated_by_model: null, payload: {} },
      { entry_id: "be_hist2_source", seq: 2, kind: "SYSTEM", factuality: "AUTOMATION", title: "信源退役", text: "信源管理退役 1 个长期无命中的检索信源。", citation: "S8", target_type: "SOURCE_EVENT", target_id: "src_event_hist_2", occurred_at: at(-45, 11, 20), created_at: at(-45, 11, 21), status: "DISMISSED", generated_by_model: null, payload: {} },
      { entry_id: "be_hist2_inferred", seq: 3, kind: "AI_INFERRED", factuality: "AI_INFERRED", title: null, text: "推断：端侧图编译与 VLA 部署共享内存池可降低峰值占用。", citation: "S5", target_type: "RELATION", target_id: "rel_edge_compile", occurred_at: at(-45, 15, 35), created_at: at(-45, 15, 36), status: "ACTIVE", generated_by_model: "deepseek-chat", payload: {} },
      { entry_id: "be_hist2_pending", seq: 4, kind: "PENDING", factuality: "PENDING", title: "候选知识已确认", text: "候选知识“算子融合白名单”已确认并写入图谱。", citation: "S6", target_type: "ENTITY", target_id: "ent_op_fusion", occurred_at: at(-45, 17, 10), created_at: at(-45, 17, 11), status: "SUPERSEDED", generated_by_model: null, payload: {} },
    ],
    next_seq: 5,
    meta: {
      ...liveBriefing.meta,
      domain_id: "dom-ai-agent",
      domain_name: "AI Agent 与复合智能系统",
      briefing_date: localDate(-45),
      counts: { news: 1, verified: 0, candidates: 0, pending: 1, inferred: 1, system: 1 },
      previous_briefing_id: "brf_ai_hist_1",
    },
  });

  const snnBriefing = copyBriefing(liveBriefing, {
    briefing_id: "brf_snn_live",
    domain_id: "dom-snn",
    domain_name: "神经形态计算与脉冲神经网络",
    briefing_date: TODAY,
    status: "LIVE",
    updated_at: at(0, 9, 20),
    citation_index: {
      ...liveBriefing.citation_index,
      S1: { label: "SNN 闭环控制研究", kind: "信源 · arXiv", url: "https://arxiv.org/abs/2401.00001", secondary: "arXiv:2401.00001" },
    },
    digest: [
      { entry_id: "be_snn_1", text: "事件驱动 SNN 控制器在低功耗四足平台上完成闭环验证。", domain_id: "dom-snn", evidence_count: 3 },
    ],
    entries: [
      { entry_id: "be_snn_1", seq: 1, kind: "VERIFIED_FACT", factuality: "VERIFIED", title: "SNN 闭环", text: "事件驱动 SNN 控制器在低功耗四足平台上完成闭环验证，控制延迟下降 38%。", citation: "S1", target_type: "ENTITY", target_id: "ent_snn", occurred_at: at(0, 8, 0), created_at: at(0, 8, 1), status: "ACTIVE", generated_by_model: null, resonance_count: 2, resonance_level: "WATCH", payload: { evidence_count: 4 } },
      { entry_id: "be_snn_2", seq: 2, kind: "PENDING", factuality: "PENDING", title: "候选知识", text: "候选知识新增“事件驱动 SNN 控制器”候选项。", citation: "S4", target_type: null, target_id: null, occurred_at: at(0, 8, 50), created_at: at(0, 8, 51), status: "ACTIVE", generated_by_model: null, payload: {} },
    ],
    next_seq: 3,
    news_scan: {
      title: "最新扫描资讯",
      summary: "扫描到 1 条神经形态硬件新品消息，尚未完成事实核验。",
      factuality: "UNVERIFIED",
      items: [
        { text: "某芯片厂商预告新一代神经形态研究芯片，声称脉冲能效提升 3 倍（未验证）。", citation: "S7", entry_id: "be_snn_n1", kind: "NEWS", factuality: "UNVERIFIED", occurred_at: at(0, 8, 5) },
      ],
      citations: ["S7"],
    },
    core_progress: {
      title: "核心进展（已验证事实）",
      summary: "1 条带原文证据的进展进入本期简报。",
      factuality: "VERIFIED",
      items: [
        { text: "事件驱动 SNN 控制器在低功耗四足平台上完成闭环验证，控制延迟下降 38%。", citation: "S1", entry_id: "be_snn_1", kind: "VERIFIED_FACT", factuality: "VERIFIED", occurred_at: at(0, 8, 0) },
      ],
      citations: ["S1"],
    },
    cross_domain: { title: "跨界候选", summary: "", factuality: "CANDIDATE", items: [], citations: [] },
    optional_commentary: null,
  });

  const embodiedBriefing = copyBriefing(liveBriefing, {
    briefing_id: "brf_emb_prev_1",
    domain_id: "dom-embodied",
    domain_name: "具身智能与多模态机器人",
    briefing_date: YESTERDAY,
    dayOffset: -1,
    status: "CLOSED",
    updated_at: at(-1, 23, 45),
    citation_index: {
      ...liveBriefing.citation_index,
      S1: { label: "VLA 开放场景抓取研究", kind: "信源 · arXiv", url: "https://arxiv.org/abs/2402.00002", secondary: "arXiv:2402.00002" },
    },
    digest: [
      { entry_id: "be_emb_1", text: "VLA 模型在 30 类开放场景物体上抓取成功率达到 78%。", domain_id: "dom-embodied", evidence_count: 4 },
    ],
    entries: [
      { entry_id: "be_emb_1", seq: 1, kind: "VERIFIED_FACT", factuality: "VERIFIED", title: "VLA 抓取", text: "VLA 模型在 30 类开放场景物体上抓取成功率达到 78%，较上代提升 11 个百分点。", citation: "S1", target_type: "ENTITY", target_id: "ent_rt2", occurred_at: at(-1, 10, 0), created_at: at(-1, 10, 1), status: "ACTIVE", generated_by_model: null, resonance_count: 2, resonance_level: "WATCH", payload: { evidence_count: 4 } },
      { entry_id: "be_emb_2", seq: 2, kind: "AI_INFERRED", factuality: "AI_INFERRED", title: "推断", text: "推断：低成本力控夹爪与 VLA 模型结合，将加速家庭场景的数据采集闭环。", citation: "S5", target_type: null, target_id: null, occurred_at: at(-1, 11, 0), created_at: at(-1, 11, 1), status: "ACTIVE", generated_by_model: null, payload: {} },
    ],
    next_seq: 3,
    news_scan: {
      title: "最新扫描资讯",
      summary: "扫描到 1 条机器人硬件消息，尚未完成事实核验。",
      factuality: "UNVERIFIED",
      items: [
        { text: "某机器人公司展示新一代灵巧手，宣称触觉分辨率提升 2 倍（未验证）。", citation: "S7", entry_id: "be_emb_n1", kind: "NEWS", factuality: "UNVERIFIED", occurred_at: at(-1, 9, 0) },
      ],
      citations: ["S7"],
    },
    core_progress: {
      title: "核心进展（已验证事实）",
      summary: "VLA 开放场景抓取能力继续提升。",
      factuality: "VERIFIED",
      items: [
        { text: "VLA 模型在 30 类开放场景物体上抓取成功率达到 78%，较上代提升 11 个百分点。", citation: "S1", entry_id: "be_emb_1", kind: "VERIFIED_FACT", factuality: "VERIFIED", occurred_at: at(-1, 10, 0) },
      ],
      citations: ["S1"],
    },
    cross_domain: { title: "跨界候选", summary: "", factuality: "CANDIDATE", items: [], citations: [] },
    optional_commentary: null,
  });

  const briefingsByDomain = {
    "dom-ai-agent": [liveBriefing, closedBriefing1, closedBriefing2, closedBriefing3, historicalBriefing1, historicalBriefing2],
    "dom-snn": [snnBriefing],
    "dom-embodied": [embodiedBriefing],
    "dom-quantum": [],
    "dom-edge": [],
  };

  const TECH_KINDS = new Set(["NEWS", "VERIFIED_FACT", "CANDIDATE"]);
  const SYSTEM_CHANGE_KINDS = new Set(["PENDING", "SYSTEM", "AI_INFERRED"]);

  function countKinds(briefing, kinds) {
    return (briefing.entries || []).filter((entry) => kinds.has(entry.kind)).length;
  }

  function summaryOf(briefing) {
    return {
      briefing_id: briefing.briefing_id,
      domain_id: briefing.domain_id,
      domain_name: briefing.domain_name,
      briefing_date: briefing.briefing_date,
      period_start: briefing.period_start,
      period_end: briefing.period_end,
      status: briefing.status,
      title: briefing.title,
      digest: briefing.digest,
      entry_count: briefing.entries.length,
      tech_entry_count: countKinds(briefing, TECH_KINDS),
      system_entry_count: countKinds(briefing, SYSTEM_CHANGE_KINDS),
      created_at: briefing.created_at,
      updated_at: briefing.updated_at,
      digest_updated_at: briefing.digest_updated_at,
      closed_at: briefing.closed_at,
    };
  }

  const briefingSummariesByDomain = {};
  const briefingFullById = {};
  Object.keys(briefingsByDomain).forEach((domainId) => {
    briefingSummariesByDomain[domainId] = briefingsByDomain[domainId].map(summaryOf);
    briefingsByDomain[domainId].forEach((briefing) => {
      briefing.tech_entry_count = countKinds(briefing, TECH_KINDS);
      briefing.system_entry_count = countKinds(briefing, SYSTEM_CHANGE_KINDS);
      briefingFullById[briefing.briefing_id] = briefing;
    });
  });

  // 内容变更是简报中系统类条目的只读投影，用于运行观测的“内容变更”演示。
  const contentChanges = [];
  const seenChangeIds = new Set();
  Object.values(briefingFullById).forEach((briefing) => {
    (briefing.entries || []).forEach((entry) => {
      if (!SYSTEM_CHANGE_KINDS.has(entry.kind)) return;
      if (seenChangeIds.has(entry.entry_id)) return;
      seenChangeIds.add(entry.entry_id);
      contentChanges.push({
        change_id: entry.entry_id,
        entry_id: entry.entry_id,
        seq: entry.seq,
        briefing_id: briefing.briefing_id,
        briefing_date: briefing.briefing_date,
        domain_id: briefing.domain_id,
        domain_name: briefing.domain_name,
        kind: entry.kind,
        factuality: entry.factuality,
        title: entry.title,
        text: entry.text,
        citation: entry.citation,
        citation_entry:
          briefing.citation_index && entry.citation
            ? briefing.citation_index[entry.citation]
            : null,
        target_type: entry.target_type,
        target_id: entry.target_id,
        occurred_at: entry.occurred_at,
        created_at: entry.created_at,
        status: entry.status,
        payload: entry.payload || {},
      });
    });
  });
  contentChanges.sort((left, right) => {
    const leftTime = new Date(left.occurred_at || left.created_at).getTime() || 0;
    const rightTime = new Date(right.occurred_at || right.created_at).getTime() || 0;
    return rightTime - leftTime;
  });

  /* ===================== 8. 治理参数 ===================== */

  const governance = {
    scout: { max_candidates_per_item: 3 },
    source: {
      zero_relevance_unbind_threshold: 20,
      no_relevant_days: 90,
      max_sources_per_domain: 15,
      max_sources_per_category: 3,
      cold_start_days: 45,
      news_scan_include_patch: false,
      max_new_sources_per_day: 10,
      max_audits_per_day: 12,
      audit_interval_hours: 24,
      discovery_search_api_enabled: false,
    },
  };

  /* ===================== 9. 模型供应商 ===================== */

  function providerModel(model_id, display_name, options) {
    const settings = options || {};
    return {
      model_id,
      display_name,
      is_custom: Boolean(settings.is_custom),
      model_kind: settings.model_kind || "CHAT",
      enabled: settings.enabled !== false,
      is_selected: Boolean(settings.is_selected),
      sort_order: settings.sort_order || 0,
    };
  }

  const providers = [
    {
      provider_id: "deepseek",
      name: "DeepSeek",
      provider_type: "OPENAI_COMPATIBLE",
      requires_key: true,
      apply_url: "https://platform.deepseek.com/api_keys",
      apply_text: "DeepSeek 开放平台",
      endpoint: "https://api.deepseek.com",
      has_key: true,
      api_key_hint: "••••1f8a",
      connected: true,
      needs_retest: false,
      last_test_ok: true,
      last_test_latency_ms: 412,
      last_test_message: "连接正常，模型列表已核对。",
      last_test_at: at(0, 8, 35),
      status: "CONNECTED",
      models: [
        providerModel("deepseek-chat", "deepseek-chat", { is_selected: true, sort_order: 1 }),
        providerModel("deepseek-reasoner", "deepseek-reasoner", { is_selected: true, sort_order: 2 }),
        providerModel("deepseek-coder", "deepseek-coder", { sort_order: 3 }),
      ],
    },
    {
      provider_id: "kimi",
      name: "Kimi (Moonshot)",
      provider_type: "OPENAI_COMPATIBLE",
      requires_key: true,
      apply_url: "https://platform.moonshot.cn/console/api-keys",
      apply_text: "Moonshot 开放平台",
      endpoint: "https://api.moonshot.cn/v1",
      has_key: true,
      api_key_hint: "••••7c21",
      connected: false,
      needs_retest: true,
      last_test_ok: null,
      last_test_latency_ms: null,
      last_test_message: null,
      last_test_at: at(-2, 16, 0),
      status: "NEEDS_RETEST",
      models: [
        providerModel("kimi-k2-0905-preview", "kimi-k2-0905-preview", { is_selected: true, sort_order: 1 }),
        providerModel("kimi-k1.5", "kimi-k1.5", { sort_order: 2 }),
      ],
    },
    {
      provider_id: "minimax",
      name: "MiniMax",
      provider_type: "OPENAI_COMPATIBLE",
      requires_key: true,
      apply_url: "https://platform.minimaxi.com/user-center/basic-information/interface-key",
      apply_text: "MiniMax 开放平台",
      endpoint: "https://api.minimax.chat/v1",
      has_key: true,
      api_key_hint: "••••3b5e",
      connected: false,
      needs_retest: false,
      last_test_ok: false,
      last_test_latency_ms: 908,
      last_test_message: "连接成功，但 1 个模型名称不可用：MiniMax-M2。",
      last_test_at: at(-1, 14, 20),
      status: "TEST_FAILED",
      models: [
        providerModel("MiniMax-M2", "MiniMax-M2", { is_selected: true }),
        providerModel("abab6.5s-chat", "abab6.5s-chat"),
      ],
    },
    {
      provider_id: "qwen",
      name: "通义千问 (Qwen)",
      provider_type: "OPENAI_COMPATIBLE",
      requires_key: true,
      apply_url: "https://bailian.console.aliyun.com/",
      apply_text: "阿里云百炼",
      endpoint: "https://dashscope.aliyuncs.com/compatible-mode/v1",
      has_key: false,
      api_key_hint: null,
      connected: false,
      needs_retest: false,
      last_test_ok: null,
      last_test_latency_ms: null,
      last_test_message: null,
      last_test_at: null,
      status: "NOT_CONFIGURED",
      models: [
        providerModel("qwen-max", "qwen-max"),
        providerModel("qwen-plus", "qwen-plus"),
        providerModel("text-embedding-v4", "text-embedding-v4", { model_kind: "EMBEDDING" }),
        providerModel("text-embedding-v3", "text-embedding-v3", { model_kind: "EMBEDDING" }),
      ],
    },
    {
      provider_id: "zai",
      name: "智谱 GLM (Z.AI)",
      provider_type: "OPENAI_COMPATIBLE",
      requires_key: true,
      apply_url: "https://open.bigmodel.cn/usercenter/apikeys",
      apply_text: "智谱开放平台",
      endpoint: "https://open.bigmodel.cn/api/paas/v4",
      has_key: true,
      api_key_hint: "••••9d42",
      connected: true,
      needs_retest: false,
      last_test_ok: true,
      last_test_latency_ms: 536,
      last_test_message: "连接正常，模型列表已核对。",
      last_test_at: at(0, 8, 38),
      status: "CONNECTED",
      models: [
        providerModel("glm-4.6", "glm-4.6", { is_selected: true }),
        providerModel("glm-4.5-air", "glm-4.5-air"),
        providerModel("embedding-3", "embedding-3", { model_kind: "EMBEDDING" }),
        providerModel("embedding-2", "embedding-2", { model_kind: "EMBEDDING" }),
      ],
    },
    {
      provider_id: "siliconflow",
      name: "硅基流动 (SiliconFlow)",
      provider_type: "OPENAI_COMPATIBLE",
      requires_key: true,
      apply_url: "https://cloud.siliconflow.cn/account/ak",
      apply_text: "硅基流动控制台",
      endpoint: "https://api.siliconflow.cn/v1",
      has_key: true,
      api_key_hint: "••••5a10",
      connected: true,
      needs_retest: false,
      last_test_ok: true,
      last_test_latency_ms: 623,
      last_test_message: "连接正常，模型列表已核对。",
      last_test_at: at(0, 8, 40),
      status: "CONNECTED",
      models: [
        providerModel("Qwen/Qwen3-235B-A22B", "Qwen/Qwen3-235B-A22B", { is_selected: true }),
        providerModel("deepseek-ai/DeepSeek-V3", "deepseek-ai/DeepSeek-V3"),
        providerModel("BAAI/bge-m3", "BAAI/bge-m3", { model_kind: "EMBEDDING" }),
        providerModel("Qwen/Qwen3-Embedding-8B", "Qwen/Qwen3-Embedding-8B", { model_kind: "EMBEDDING" }),
      ],
    },
    {
      provider_id: "ollama",
      name: "Ollama",
      provider_type: "OLLAMA",
      requires_key: false,
      apply_url: "https://ollama.com/download",
      apply_text: "安装 Ollama",
      endpoint: "http://localhost:11434",
      has_key: false,
      api_key_hint: null,
      connected: false,
      needs_retest: false,
      last_test_ok: null,
      last_test_latency_ms: null,
      last_test_message: null,
      last_test_at: null,
      status: "NO_KEY_REQUIRED",
      models: [
        providerModel("llama3.2", "llama3.2"),
        providerModel("qwen2.5", "qwen2.5"),
        providerModel("nomic-embed-text", "nomic-embed-text", { model_kind: "EMBEDDING" }),
      ],
    },
  ];

  const availableModels = [
    { provider_id: "deepseek", provider_name: "DeepSeek", model_id: "deepseek-chat", display_name: "deepseek-chat", is_startup_default: true },
    { provider_id: "deepseek", provider_name: "DeepSeek", model_id: "deepseek-reasoner", display_name: "deepseek-reasoner", is_startup_default: false },
    { provider_id: "zai", provider_name: "智谱 GLM (Z.AI)", model_id: "glm-4.6", display_name: "glm-4.6", is_startup_default: false },
    { provider_id: "siliconflow", provider_name: "硅基流动 (SiliconFlow)", model_id: "Qwen/Qwen3-235B-A22B", display_name: "Qwen/Qwen3-235B-A22B", is_startup_default: false },
  ];

  const embeddingStatus = {
    configured: true,
    provider_id: "zai",
    model_id: "embedding-3",
    provider_name: "智谱 GLM (Z.AI)",
    dimension: 2048,
    indexed_entity_count: 11,
    total_entity_count: 14,
    pending_entity_count: 3,
    last_indexed_at: at(0, 8, 45),
    last_error: null,
  };

  const remoteModels = {
    deepseek: { models: ["deepseek-chat", "deepseek-reasoner", "deepseek-coder"], model_kinds: { "deepseek-chat": "CHAT", "deepseek-reasoner": "CHAT", "deepseek-coder": "CHAT" } },
    kimi: { models: ["kimi-k2-0905-preview", "kimi-k1.5", "kimi-k2-thinking"], model_kinds: { "kimi-k2-0905-preview": "CHAT", "kimi-k1.5": "CHAT", "kimi-k2-thinking": "CHAT" } },
    minimax: { models: ["MiniMax-M2", "abab6.5s-chat", "MiniMax-Text-01"], model_kinds: { "MiniMax-M2": "CHAT", "abab6.5s-chat": "CHAT", "MiniMax-Text-01": "CHAT" } },
    qwen: { models: ["qwen-max", "qwen-plus", "text-embedding-v4", "text-embedding-v3"], model_kinds: { "qwen-max": "CHAT", "qwen-plus": "CHAT", "text-embedding-v4": "EMBEDDING", "text-embedding-v3": "EMBEDDING" } },
    zai: { models: ["glm-4.6", "glm-4.5-air", "embedding-3", "embedding-2"], model_kinds: { "glm-4.6": "CHAT", "glm-4.5-air": "CHAT", "embedding-3": "EMBEDDING", "embedding-2": "EMBEDDING" } },
    siliconflow: { models: ["Qwen/Qwen3-235B-A22B", "deepseek-ai/DeepSeek-V3", "BAAI/bge-m3", "Qwen/Qwen3-Embedding-8B"], model_kinds: { "Qwen/Qwen3-235B-A22B": "CHAT", "deepseek-ai/DeepSeek-V3": "CHAT", "BAAI/bge-m3": "EMBEDDING", "Qwen/Qwen3-Embedding-8B": "EMBEDDING" } },
    ollama: { models: ["llama3.2", "qwen2.5", "nomic-embed-text"], model_kinds: { "llama3.2": "CHAT", "qwen2.5": "CHAT", "nomic-embed-text": "EMBEDDING" } },
  };

  const providerTestScenarios = {
    deepseek: { ok: true, latency_ms: 388, message: "连接正常，全部 3 个模型均可访问。", issues: [] },
    kimi: {
      ok: false,
      latency_ms: 744,
      message: "连接成功，但 1 个模型名称不可用：kimi-k1.5。",
      issues: [{ model_id: "kimi-k1.5", suggestion: "kimi-k2-0905-preview" }],
    },
    minimax: {
      ok: false,
      latency_ms: 902,
      message: "连接成功，但 1 个模型名称不可用：MiniMax-M2。",
      issues: [{ model_id: "MiniMax-M2", suggestion: "MiniMax-Text-01" }],
    },
    qwen: { ok: true, latency_ms: 620, message: "连接正常，4 个模型均可访问。", issues: [] },
    zai: { ok: true, latency_ms: 505, message: "连接正常，全部 4 个模型均可访问。", issues: [] },
    siliconflow: { ok: true, latency_ms: 587, message: "连接正常，全部 4 个模型均可访问。", issues: [] },
    ollama: { ok: true, latency_ms: 46, message: "Ollama 连接成功，本地模型列表已同步。", issues: [] },
  };

  /* ===================== 10. 检索与核验工具 ===================== */

  const searchToolProviders = [
    {
      provider_type: "TAVILY",
      name: "Tavily",
      default_endpoint: "https://api.tavily.com",
      requires_key: true,
      apply_url: "https://app.tavily.com/home",
      apply_text: "Tavily 控制台",
      description: "面向 AI 应用的网页检索 API；返回标题、链接与摘要，用于事实核查与 Atlas 联网检索。",
      endpoint_placeholder: "https://api.tavily.com",
    },
    {
      provider_type: "SEARXNG",
      name: "SearXNG",
      default_endpoint: "http://localhost:8080",
      requires_key: false,
      apply_url: "https://docs.searxng.org/",
      apply_text: "SearXNG 文档",
      description: "可自托管的元搜索引擎；需在实例配置中启用 JSON 输出。API Key 可选，仅在实例启用鉴权时填写。",
      endpoint_placeholder: "http://localhost:8080",
    },
  ];

  const searchTools = [
    {
      id: "st_tavily_primary",
      name: "Tavily · 主检索",
      provider_type: "TAVILY",
      provider_name: "Tavily",
      endpoint: "https://api.tavily.com",
      requires_key: true,
      has_key: true,
      api_key_hint: "••••9f3a",
      status: "CONNECTED",
      is_enabled: true,
      last_test_at: at(0, 8, 42),
      last_latency_ms: 612,
      last_error: null,
      created_at: at(-20, 10, 0),
      updated_at: at(0, 8, 42),
    },
    {
      id: "st_searxng_local",
      name: "SearXNG · 自托管",
      provider_type: "SEARXNG",
      provider_name: "SearXNG",
      endpoint: "http://127.0.0.1:8080/search",
      requires_key: false,
      has_key: false,
      api_key_hint: null,
      status: "UNTESTED",
      is_enabled: true,
      last_test_at: null,
      last_latency_ms: null,
      last_error: null,
      created_at: at(-3, 15, 0),
      updated_at: at(-3, 15, 0),
    },
    {
      id: "st_tavily_backup",
      name: "Tavily · 备用",
      provider_type: "TAVILY",
      provider_name: "Tavily",
      endpoint: "https://api.tavily.com",
      requires_key: true,
      has_key: true,
      api_key_hint: "••••2b8c",
      status: "ERROR",
      is_enabled: true,
      last_test_at: at(-1, 16, 30),
      last_latency_ms: 1880,
      last_error: "401 Unauthorized：API Key 无效或已过期。",
      created_at: at(-30, 11, 0),
      updated_at: at(-1, 16, 30),
    },
    {
      id: "st_searxng_internal",
      name: "SearXNG · 内部索引",
      provider_type: "SEARXNG",
      provider_name: "SearXNG",
      endpoint: "https://search.internal.example/api",
      requires_key: false,
      has_key: false,
      api_key_hint: null,
      status: "DISABLED",
      is_enabled: false,
      last_test_at: at(-12, 9, 0),
      last_latency_ms: 320,
      last_error: null,
      created_at: at(-60, 9, 0),
      updated_at: at(-12, 9, 0),
    },
  ];

  /* ===================== 11. 运行观测 ===================== */

  const executionUsage = {
    days: 30,
    since: at(-30, 0, 0),
    total_runs: 1491,
    total_tokens: 4136400,
    usage_missing_runs: 5,
    items: [
      { unit_key: "atlas", display_name: "Atlas", unit_type: "AGENT", group_label: "前台 Agent", work_unit: "对话轮次", role: "Atlas：意图路由、只读查询、PROPOSE 与候选草稿", runs: 128, running: 0, succeeded: 122, degraded: 3, failed: 3, cancelled: 0, success_rate: 0.953, avg_duration_ms: 3200, avg_model_duration_ms: 2400, prompt_tokens: 150000, completion_tokens: 32000, total_tokens: 182000, tokens_per_run: 1421.9, tokens_per_success: 1456, failed_tokens: 6000, token_runs: 128, usage_missing_runs: 0, last_run_at: at(0, 9, 12) },
      { unit_key: "domain_scout", display_name: "领域侦察", unit_type: "WORKFLOW", group_label: "后台工作流", work_unit: "文章", role: "逐篇发现跨界候选领域", runs: 418, running: 0, succeeded: 410, degraded: 0, failed: 8, cancelled: 0, success_rate: 0.981, avg_duration_ms: 1900, avg_model_duration_ms: 1800, prompt_tokens: 720000, completion_tokens: 140000, total_tokens: 860000, tokens_per_run: 2057.4, tokens_per_success: 2097.6, failed_tokens: 18000, token_runs: 418, usage_missing_runs: 0, last_run_at: at(0, 9, 8) },
      { unit_key: "knowledge_extraction", display_name: "知识抽取", unit_type: "WORKFLOW", group_label: "后台工作流", work_unit: "处理行", role: "抽取实体与关系候选", runs: 620, running: 2, succeeded: 590, degraded: 10, failed: 20, cancelled: 0, success_rate: 0.952, avg_duration_ms: 4820, avg_model_duration_ms: 3600, prompt_tokens: 1800000, completion_tokens: 220000, total_tokens: 2020000, tokens_per_run: 3258.1, tokens_per_success: 3423.7, failed_tokens: 86000, token_runs: 615, usage_missing_runs: 5, last_run_at: at(0, 9, 10) },
      { unit_key: "domain_curation", display_name: "领域策展", unit_type: "WORKFLOW", group_label: "后台工作流", work_unit: "候选", role: "准入判断、命名与章程", runs: 36, running: 1, succeeded: 32, degraded: 3, failed: 1, cancelled: 0, success_rate: 0.889, avg_duration_ms: 12400, avg_model_duration_ms: 9600, prompt_tokens: 180000, completion_tokens: 30000, total_tokens: 210000, tokens_per_run: 5833.3, tokens_per_success: 6562.5, failed_tokens: 4000, token_runs: 35, usage_missing_runs: 0, last_run_at: at(-1, 18, 40) },
      { unit_key: "source_management", display_name: "信源管理", unit_type: "WORKFLOW", group_label: "后台工作流", work_unit: "发现/审计任务", role: "发现、探测、绑定与审计信源", runs: 52, running: 1, succeeded: 48, degraded: 2, failed: 2, cancelled: 0, success_rate: 0.923, avg_duration_ms: 18600, avg_model_duration_ms: 3000, prompt_tokens: 84000, completion_tokens: 12000, total_tokens: 96000, tokens_per_run: 1846.2, tokens_per_success: 2000, failed_tokens: 3000, token_runs: 52, usage_missing_runs: 0, last_run_at: at(0, 8, 55) },
      { unit_key: "graph_completion", display_name: "图谱补全", unit_type: "WORKFLOW", group_label: "后台工作流", work_unit: "补全任务", role: "孤岛桥接与领域补全", runs: 74, running: 0, succeeded: 68, degraded: 4, failed: 2, cancelled: 0, success_rate: 0.919, avg_duration_ms: 8600, avg_model_duration_ms: 6400, prompt_tokens: 360000, completion_tokens: 60000, total_tokens: 420000, tokens_per_run: 5675.7, tokens_per_success: 6176.5, failed_tokens: 9000, token_runs: 74, usage_missing_runs: 0, last_run_at: at(-1, 21, 15) },
      { unit_key: "briefing", display_name: "简报生成", unit_type: "WORKFLOW", group_label: "后台工作流", work_unit: "知识条目", role: "每日简报与认知演化摘要", runs: 96, running: 0, succeeded: 90, degraded: 6, failed: 0, cancelled: 0, success_rate: 0.938, avg_duration_ms: 4200, avg_model_duration_ms: 3800, prompt_tokens: 150000, completion_tokens: 30000, total_tokens: 180000, tokens_per_run: 1875, tokens_per_success: 2000, failed_tokens: 0, token_runs: 96, usage_missing_runs: 0, last_run_at: at(0, 8, 30) },
      { unit_key: "gatekeeper", display_name: "事实核查", unit_type: "WORKFLOW", group_label: "Atlas 子流程", work_unit: "投喂校验", role: "联网事实核查与本地查重", runs: 12, running: 0, succeeded: 11, degraded: 1, failed: 0, cancelled: 0, success_rate: 0.917, avg_duration_ms: 6400, avg_model_duration_ms: 5200, prompt_tokens: 24000, completion_tokens: 4000, total_tokens: 28000, tokens_per_run: 2333.3, tokens_per_success: 2545.5, failed_tokens: 0, token_runs: 12, usage_missing_runs: 0, last_run_at: at(-1, 11, 0) },
      { unit_key: "domain_profile", display_name: "领域画像补齐", unit_type: "MODEL_TASK", group_label: "其他模型调用", work_unit: "任务", role: "存量领域研究画像", runs: 0, running: 0, succeeded: 0, degraded: 0, failed: 0, cancelled: 0, success_rate: null, avg_duration_ms: null, avg_model_duration_ms: null, prompt_tokens: null, completion_tokens: null, total_tokens: null, tokens_per_run: null, tokens_per_success: null, failed_tokens: null, token_runs: 0, usage_missing_runs: 0, last_run_at: null },
      { unit_key: "domain_name_review", display_name: "名称 AI 评审", unit_type: "MODEL_TASK", group_label: "其他模型调用", work_unit: "评审", role: "领域命名只读评审", runs: 3, running: 0, succeeded: 3, degraded: 0, failed: 0, cancelled: 0, success_rate: 1, avg_duration_ms: 2100, avg_model_duration_ms: 2000, prompt_tokens: 10000, completion_tokens: 2400, total_tokens: 12400, tokens_per_run: 4133.3, tokens_per_success: 4133.3, failed_tokens: 0, token_runs: 3, usage_missing_runs: 0, last_run_at: at(-2, 10, 0) },
      { unit_key: "embedding", display_name: "向量化", unit_type: "MODEL_SERVICE", group_label: "其他模型调用", work_unit: "批次/文本", role: "实体索引与语义查重", metrics_available: true, runs: 52, running: 0, succeeded: 50, degraded: 1, failed: 1, cancelled: 0, success_rate: 0.962, avg_duration_ms: 850, avg_model_duration_ms: 820, prompt_tokens: 128000, completion_tokens: 0, total_tokens: 128000, tokens_per_run: 2461.5, tokens_per_success: 2560, failed_tokens: 1200, token_runs: 52, usage_missing_runs: 0, last_run_at: at(0, 8, 55) },
    ],
    recent_failures: [
      { run_id: "run_demo_1", unit_key: "knowledge_extraction", display_name: "知识抽取", unit_type: "WORKFLOW", status: "FAILED", started_at: at(-1, 18, 20), duration_ms: 302000, model_duration_ms: 288000, total_tokens: 6400, error_message: "抽取模型返回空结果；原文可能只有摘要。", run_ref_type: "PROCESSING_ROW", run_ref_id: "src_arxiv_ai:dom-ai-agent" },
      { run_id: "run_demo_2", unit_key: "domain_scout", display_name: "领域侦察", unit_type: "WORKFLOW", status: "FAILED", started_at: at(-1, 17, 5), duration_ms: 118000, model_duration_ms: 96000, total_tokens: 2800, error_message: "候选预算已用尽。", run_ref_type: "SOURCE_DOMAIN", run_ref_id: "src_nm_rss:dom-snn" },
      { run_id: "run_demo_3", unit_key: "source_management", display_name: "信源管理", unit_type: "WORKFLOW", status: "DEGRADED", started_at: at(-2, 9, 10), duration_ms: 21400, model_duration_ms: 3000, total_tokens: 1200, error_message: "信源查询计划回退确定性模板。", run_ref_type: "JOB", run_ref_id: "job_source_demo" },
      { run_id: "run_demo_4", unit_key: "graph_completion", display_name: "图谱补全", unit_type: "WORKFLOW", status: "DEGRADED", started_at: at(-2, 15, 0), duration_ms: 9800, model_duration_ms: 7800, total_tokens: 4600, error_message: "部分孤岛补全失败。", run_ref_type: "JOB", run_ref_id: "job_bridge_demo" },
      { run_id: "run_demo_5", unit_key: "briefing", display_name: "简报生成", unit_type: "WORKFLOW", status: "DEGRADED", started_at: at(-3, 8, 30), duration_ms: 4200, model_duration_ms: 3600, total_tokens: 900, error_message: "简报条目模型生成失败，使用模板。", run_ref_type: "BRIEFING_ENTRY", run_ref_id: null },
    ],
  };

  const executionRunDetails = [
    ...executionUsage.recent_failures,
    { run_id: "run_demo_6", unit_key: "knowledge_extraction", display_name: "知识抽取", unit_type: "WORKFLOW", status: "DEGRADED", started_at: at(-1, 19, 5), duration_ms: 226000, model_duration_ms: 191000, total_tokens: 4200, error_message: "部分段落未命中证据原文，已降级使用摘要。", run_ref_type: "PROCESSING_ROW", run_ref_id: "src_nature_rss:dom-ai-agent" },
    { run_id: "run_demo_7", unit_key: "knowledge_extraction", display_name: "知识抽取", unit_type: "WORKFLOW", status: "FAILED", started_at: at(-2, 22, 10), duration_ms: 158000, model_duration_ms: 132000, total_tokens: 3100, error_message: "模型输出缺少 evidence_quote，拒绝写入候选。", run_ref_type: "PROCESSING_ROW", run_ref_id: "src_web_openai:dom-ai-agent" },
  ];

  const executionRuns = executionRunDetails.reduce(
    (groups, run) => {
      const bucket = groups[run.unit_key] || { items: [], truncated: false };
      bucket.items.push(run);
      groups[run.unit_key] = bucket;
      return groups;
    },
    {},
  );
  if (executionRuns.knowledge_extraction) {
    executionRuns.knowledge_extraction.truncated = true;
  }

  // Legacy alias for historical prototype snapshots (index2/index3).
  // The canonical prototype (index.html) uses executionUsage instead.
  const toolUsage = {
    days: 30,
    since: at(-30, 0, 0),
    total_calls: 0,
    items: [],
  };

  const ingestionSources = [
    { source_id: "src_arxiv_ai", name: "arXiv cs.AI / cs.RO 论文流", adapter_type: "ARXIV", status: "ACTIVE", last_attempt_at: at(0, 9, 0), last_fetched_at: at(0, 9, 0), last_failed_job_at: null, last_error: null, consecutive_failures: 0, consecutive_empty_fetches: 0, schedule_reason: "SCHEDULED", active_job_status: null, issue_type: null, issue_severity: null, issue_message: null, domain_ids: ["dom-ai-agent", "dom-embodied", "dom-snn"] },
    { source_id: "src_nature_rss", name: "Nature Machine Intelligence RSS 流", adapter_type: "RSS_ATOM", status: "ACTIVE", last_attempt_at: at(0, 8, 30), last_fetched_at: at(0, 8, 30), last_failed_job_at: null, last_error: null, consecutive_failures: 0, consecutive_empty_fetches: 0, schedule_reason: "SCHEDULED", active_job_status: null, issue_type: null, issue_severity: null, issue_message: null, domain_ids: ["dom-ai-agent"] },
    { source_id: "src_web_openai", name: "OpenAI News 网页监控", adapter_type: "WEB_MONITOR", status: "ACTIVE", last_attempt_at: at(0, 9, 12), last_fetched_at: at(-1, 9, 12), last_failed_job_at: at(0, 9, 12), last_error: "请求超时，将自动重试。", consecutive_failures: 1, consecutive_empty_fetches: 0, schedule_reason: "SCHEDULED", active_job_status: "RUNNING", issue_type: null, issue_severity: null, issue_message: null, domain_ids: ["dom-ai-agent"] },
    { source_id: "src_s2_agents", name: "Semantic Scholar · Multi-Agent 检索", adapter_type: "SEMANTIC_SCHOLAR", status: "PAUSED", last_attempt_at: at(-2, 8, 15), last_fetched_at: at(-3, 8, 15), last_failed_job_at: at(-2, 8, 15), last_error: "Semantic Scholar 公共接口限流：429 Too Many Requests", consecutive_failures: 2, consecutive_empty_fetches: 0, schedule_reason: "PAUSED", active_job_status: null, issue_type: "PAUSED_WITH_ERROR", issue_severity: "warning", issue_message: "已暂停；最近错误：Semantic Scholar 公共接口限流：429 Too Many Requests", domain_ids: ["dom-ai-agent"] },
    { source_id: "src_qbit_rss", name: "量子位 RSS 流", adapter_type: "RSS_ATOM", status: "ACTIVE", last_attempt_at: null, last_fetched_at: at(-30, 8, 0), last_failed_job_at: null, last_error: null, consecutive_failures: 0, consecutive_empty_fetches: 0, schedule_reason: "NO_ACTIVE_DOMAIN", active_job_status: null, issue_type: null, issue_severity: null, issue_message: null, domain_ids: ["dom-quantum"] },
    { source_id: "src_github_vllm", name: "vLLM Release 动态", adapter_type: "GITHUB_TOPIC", status: "ACTIVE", last_attempt_at: at(-2, 7, 50), last_fetched_at: at(-2, 7, 50), last_failed_job_at: null, last_error: null, consecutive_failures: 0, consecutive_empty_fetches: 0, schedule_reason: "SCHEDULED", active_job_status: null, issue_type: "STALLED", issue_severity: "warning", issue_message: "距上次抓取尝试已超过约 12 小时，且当前没有进行中的任务。", domain_ids: ["dom-ai-agent"] },
    { source_id: "src_nm_rss", name: "Neuromorphic News RSS", adapter_type: "RSS_ATOM", status: "ACTIVE", last_attempt_at: at(0, 8, 0), last_fetched_at: at(-3, 11, 10), last_failed_job_at: at(0, 8, 0), last_error: "解析失败：feed 中缺少 pubDate。", consecutive_failures: 3, consecutive_empty_fetches: 0, schedule_reason: "SCHEDULED", active_job_status: "PENDING", issue_type: "FETCH_FAILED", issue_severity: "danger", issue_message: "连续失败 3 次：解析失败：feed 中缺少 pubDate。", domain_ids: ["dom-snn"] },
    { source_id: "src_s2_empty", name: "Semantic Scholar · 脉冲编码检索", adapter_type: "SEMANTIC_SCHOLAR", status: "ACTIVE", last_attempt_at: at(0, 8, 40), last_fetched_at: at(0, 8, 40), last_failed_job_at: null, last_error: null, consecutive_failures: 0, consecutive_empty_fetches: 3, schedule_reason: "SCHEDULED", active_job_status: null, issue_type: "EMPTY_FETCH", issue_severity: "warning", issue_message: "连续 3 次成功抓取均未获取到任何条目，请检查查询条件或信源地址是否仍然有效。", domain_ids: ["dom-snn"] },
  ];

  const ingestionStatus = {
    found: true,
    problems_only: true,
    scope: { domain_id: null, domain_name: null },
    summary: {
      data_source_count: 8,
      active_source_count: 7,
      paused_source_count: 1,
      failing_source_count: 3,
      problem_source_count: 4,
      healthy_source_count: 4,
      failed_source_count: 1,
      empty_fetch_source_count: 1,
      stalled_source_count: 1,
      retrying_source_count: 1,
      paused_with_error_count: 1,
      active_job_count: 2,
      processing_counts: { PENDING: 6, RUNNING: 2, DONE: 320, FAILED: 2 },
      stuck_processing_count: 1,
      retrying_processing_count: 1,
      exhausted_processing_count: 1,
    },
    sources: ingestionSources,
    sources_truncated: false,
    issues_truncated: false,
    failed_processing_truncated: false,
    recent_jobs: [
      { job_id: "job_fetch_9f2c", source_id: "src_web_openai", source_name: "OpenAI News 网页监控", trigger_source: "MANUAL", status: "RUNNING", raw_item_count: 8, new_source_count: 2, dispatched_count: 2, error_message: null, created_at: at(0, 9, 12), started_at: at(0, 9, 12), finished_at: null },
      { job_id: "job_fetch_83ab", source_id: "src_arxiv_ai", source_name: "arXiv cs.AI / cs.RO 论文流", trigger_source: "SCHEDULER", status: "COMPLETED", raw_item_count: 50, new_source_count: 12, dispatched_count: 10, error_message: null, created_at: at(0, 9, 0), started_at: at(0, 9, 0), finished_at: at(0, 9, 2) },
    ],
    failed_processing: [
      { domain_id: "dom-ai-agent", domain_name: "AI Agent 与复合智能系统", source_id: "src_arxiv_ai", source_title: "Reasoning with Verifiers at Inference Time", attempts: 3, last_error: "抽取模型返回空结果；原文可能只有摘要。", next_retry_at: at(1, 9, 0), retryable: true, updated_at: at(0, 8, 30) },
      { domain_id: "dom-snn", domain_name: "神经形态计算与脉冲神经网络", source_id: "src_nm_rss", source_title: "Neuromorphic hardware update", attempts: 2, last_error: "原文链接返回 403。", next_retry_at: null, retryable: false, updated_at: at(-1, 15, 0) },
    ],
    note: null,
  };

  /* ===================== 12. Atlas 会话 / 消息 / Action ===================== */

  const atlasActions = {
    intelAwait: {
      action_id: "act_01J8INTEL",
      action_type: "INTEL_SUBMISSION",
      status: "AWAITING_CONFIRMATION",
      options: ["CONFIRM_INGEST", "CONFIRM_CORRECTED", "FORCED_INGEST", "SKIP"],
      input: {},
      result: {
        fact_check_verdict: "SUSPICIOUS_OR_ERROR",
        value_verdict: "HIGH_VALUE",
        fact_check_notes:
          "主要结论与检索到的官方文档一致，但“推理成本下降 40%”缺少直接来源。",
        value_notes: "与现有 GRPO 节点形成互补，值得入库。",
        note: "系统在严格防幻觉约束下完成核验；未验证内容不会被标记为事实。",
        claim_details: [
          {
            claim: "DeepSeek-R1 使用 GRPO 进行纯强化学习训练。",
            is_accurate: true,
            discrepancy_reason: null,
            supporting_url: "https://arxiv.org/abs/2501.12948",
          },
          {
            claim: "推理成本相比上一代下降 40%。",
            is_accurate: false,
            discrepancy_reason: "官方材料未给出该数字，可能来自二手解读。",
            supporting_url: "https://api-docs.deepseek.com/news/",
          },
        ],
        web_evidence: [
          { title: "DeepSeek-R1: Incentivizing Reasoning Capability in LLMs via Reinforcement Learning", url: "https://arxiv.org/abs/2501.12948" },
          { title: "DeepSeek API 更新日志", url: "https://api-docs.deepseek.com/news/" },
        ],
        suggested_correction:
          "DeepSeek-R1 通过 GRPO 实现纯强化学习训练；官方未披露具体的推理成本下降比例。",
        target_domain_name: "AI Agent 与复合智能系统",
        target_domain_ids: ["dom-ai-agent", "dom-embodied", "dom-quantum"],
        summary: "来自 arXiv:2501.12948 的投喂等待确认目标领域后入库。",
      },
      fact_check_record_id: "fc_20261209_001",
      job_id: null,
      job_status: null,
      progress: null,
      error_message: null,
      created_at: at(0, 9, 5),
      updated_at: at(0, 9, 5),
    },
    graphEditAwait: {
      action_id: "act_01J8GRAPH",
      action_type: "GRAPH_EDIT",
      status: "AWAITING_CONFIRMATION",
      options: ["CONFIRM", "CANCEL"],
      input: {},
      result: {
        target_domain_name: "AI Agent 与复合智能系统",
        operation_label: "新建实体与关系",
        target_name: "推理时计算扩展 (Test-time Compute)",
        write_marker: "AI_INFERRED",
        write_marker_label: "AI 推断标记（无原文证据）",
        changes: [
          { field: "name", label: "节点名称", before: null, after: "推理时计算扩展 (Test-time Compute)" },
          { field: "definition", label: "节点定义", before: null, after: "通过增加采样预算并引入验证器筛选，在推理阶段提升答案可靠性的技术族。" },
          { field: "aliases", label: "别名", before: null, after: "Test-time Scaling\n推理时扩展" },
        ],
        preview_status: "READY",
        preview_items: {
          entities: [
            { name: "验证器模型 (Verifier)", entity_type: "工具框架", custom_definition: null, rationale: "与推理时扩展常成对出现" },
          ],
          relations: [
            { source: "推理时计算扩展", target: "GRPO", relation_type: "优化", rationale: "更多采样预算可提升 GRPO 训练的稳定性" },
          ],
        },
        rationale: "用户在对话中要求将测试时扩展作为独立节点加入图谱，并接受 AI 推断标记。",
        evidence_note: "本次修改不新增原文证据；关系由 AI 推断生成，确认后可在图谱详情中查看推断依据。",
        summary: "新建「推理时计算扩展」并预览建议关系，等待确认。",
      },
      fact_check_record_id: null,
      job_id: null,
      job_status: null,
      progress: null,
      error_message: null,
      created_at: at(0, 8, 45),
      updated_at: at(0, 8, 45),
    },
    revisionAwait: {
      action_id: "act_01J8REVISION",
      action_type: "DOMAIN_REVISION",
      status: "AWAITING_CONFIRMATION",
      options: ["CONFIRM", "CANCEL"],
      input: {},
      result: {
        target_domain_name: "AI Agent 与复合智能系统",
        operation_label: "修订领域元数据与信源订阅",
        target_name: "AI Agent 与复合智能系统",
        write_marker_label: "用户确认修改（不新增原文证据）",
        changes: [
          {
            field: "description",
            label: "领域定义",
            before:
              "聚焦大模型推理机制、强化学习自主演进（GRPO/MCTS）与多智能体拓扑协同。",
            after:
              "聚焦大模型推理机制、强化学习自主演进（GRPO/MCTS）、推理时计算扩展与多智能体拓扑协同，覆盖从训练范式到部署编排的完整链路。",
          },
          {
            field: "keywords",
            label: "关键词",
            before: "GRPO, MCTS, multi-agent",
            after: "GRPO, MCTS, multi-agent, reasoning, verifier",
          },
        ],
        source_changes: {
          before_count: 3,
          after_count: 4,
          added: [
            { id: "src_s2_agents", name: "Semantic Scholar · Multi-Agent 检索", status: "PAUSED" },
          ],
          removed: [
            { id: "src_retired_arxiv", name: "arXiv cs.LG 论文流（旧）", status: "PAUSED" },
          ],
          claimed: [
            { id: "src_web_openai", name: "OpenAI News 网页监控", status: "ACTIVE" },
          ],
        },
        source_impact_note:
          "新增订阅只处理生效后新出现或内容变化的内容，不回溯历史；移除订阅不会删除共享信源与既有证据。",
        warnings: ["名称创建后不可修改；本次仅调整定义、关键词与信源。"],
        rationale: "用户希望把推理时计算扩展纳入领域边界，并清理旧信源。",
        evidence_note: "领域元数据修改不会新增原文证据。",
      },
      fact_check_record_id: null,
      job_id: null,
      job_status: null,
      progress: null,
      error_message: null,
      created_at: at(0, 8, 10),
      updated_at: at(0, 8, 10),
    },
    enrichRunning: {
      action_id: "act_01J8ENRICH",
      action_type: "DOMAIN_ENRICHMENT",
      status: "RUNNING",
      options: [],
      input: {},
      result: {
        target_domain_name: "AI Agent 与复合智能系统",
        mode_label: "LLM 推断",
        requested_entity_count: 4,
        requested_relation_count: 6,
        write_marker: "AI_INFERRED",
        preview_status: "READY",
        preview_items: {
          entities: [
            { name: "验证器模型 (Verifier)", entity_type: "工具框架", custom_definition: null, rationale: "推理时扩展依赖验证器进行候选筛选" },
            { name: "推理预算调度", entity_type: "开放自定义", custom_definition: "根据任务难度动态分配采样与验证预算的机制。", rationale: "连接推理时扩展与成本控制" },
          ],
          relations: [
            { source: "推理时计算扩展", target: "验证器模型 (Verifier)", relation_type: "依赖", rationale: "没有验证器就无法有效筛选采样结果" },
            { source: "推理预算调度", target: "推理时计算扩展", relation_type: "优化", rationale: "动态预算降低平均推理成本" },
          ],
        },
        preview_counts: { entities: 4, relations: 6 },
        progress: { stage: "VALIDATING", percent: 72, message: "正在校验补全关系的证据一致性…" },
        job_status: "RUNNING",
        enrichment_result: null,
      },
      fact_check_record_id: null,
      job_id: "job_enrich_01",
      job_status: "RUNNING",
      progress: { stage: "VALIDATING", percent: 72, message: "正在校验补全关系的证据一致性…" },
      error_message: null,
      created_at: at(0, 8, 20),
      updated_at: at(0, 9, 18),
    },
    enrichCompleted: {
      action_id: "act_01J8ENRICH_DONE",
      action_type: "DOMAIN_ENRICHMENT",
      status: "RUNNING",
      options: [],
      input: {},
      result: {
        target_domain_name: "AI Agent 与复合智能系统",
        mode_label: "LLM 推断",
        requested_entity_count: 4,
        requested_relation_count: 6,
        write_marker: "AI_INFERRED",
        preview_status: "READY",
        preview_items: { entities: [], relations: [] },
        progress: { stage: "COMPLETED", percent: 100, message: "领域补全已完成" },
        job_status: "COMPLETED",
        enrichment_result: {
          added_entities: 4,
          added_relations: 6,
          duplicates_count: 2,
          conflicts_count: 1,
          orphans_pending: 0,
          conflicts: [
            { name: "MCTS 变体", reason: "同名节点已存在于领域内，保留原节点。" },
          ],
        },
      },
      fact_check_record_id: null,
      job_id: "job_enrich_02",
      job_status: "COMPLETED",
      progress: { stage: "COMPLETED", percent: 100, message: "领域补全已完成" },
      error_message: null,
      created_at: at(-1, 15, 0),
      updated_at: at(-1, 15, 4),
    },
    briefingLegacy: {
      action_id: "act_01J7BRIEF",
      action_type: "BRIEFING_GENERATION",
      status: "COMPLETED",
      options: [],
      input: {},
      result: {
        target_domain_name: "AI Agent 与复合智能系统",
        briefing_date: YESTERDAY,
        mode_label: "业务表投影",
        write_marker: "IMMUTABLE_SNAPSHOT",
        sections: ["最新扫描资讯", "核心进展", "跨界候选", "自动化与待确认变更", "孤岛与 AI 推断"],
        progress: { stage: "COMPLETED", percent: 100, message: "简报已生成" },
        job_status: "COMPLETED",
        briefing_result: { briefing_id: "brf_ai_prev_1", briefing_date: YESTERDAY },
      },
      fact_check_record_id: null,
      job_id: "job_briefing_01",
      job_status: "COMPLETED",
      progress: { stage: "COMPLETED", percent: 100, message: "简报已生成" },
      error_message: null,
      created_at: at(-1, 23, 0),
      updated_at: at(-1, 23, 1),
    },
    graphFailed: {
      action_id: "act_01J8FAILED",
      action_type: "GRAPH_EDIT",
      status: "RUNNING",
      options: [],
      input: {},
      result: {
        target_domain_name: "AI Agent 与复合智能系统",
        operation_label: "关系推断",
        target_name: "推理时计算扩展",
        write_marker: "AI_INFERRED",
        write_marker_label: "AI 推断标记（无原文证据）",
        changes: [],
        preview_status: "FAILED",
        preview_error: "关系推断超时：模型在 60 秒内未返回结果。",
        progress: { stage: "FAILED", percent: 40, message: "关系推断失败" },
        job_status: "FAILED",
      },
      fact_check_record_id: null,
      job_id: "job_graph_failed",
      job_status: "FAILED",
      progress: { stage: "FAILED", percent: 40, message: "关系推断失败" },
      error_message: "关系推断超时：模型在 60 秒内未返回结果。",
      created_at: at(-1, 14, 0),
      updated_at: at(-1, 14, 1),
    },
  };

  /* 领域名称 AI 评审（编辑弹窗内只读预演） */
  const domainNameReviewSamples = {
    needsAdjustment: {
      verdict: "NEEDS_ADJUSTMENT",
      changed: true,
      deterministic: { valid: true, unique: true, errors: [], conflicts: [] },
      assessment: {
        verdict: "NEEDS_ADJUSTMENT",
        fit: "GOOD",
        overlap_notes:
          "与「AI Agent 与复合智能系统」共享推理主题；建议用“推理增强 / 验证器”限定差异。",
        marketing_risk:
          "“智能体”是泛化词，单独使用会让领域边界显得营销化。",
        suggestions: ["复合推理增强系统", "推理增强智能体系统"],
        summary:
          "方向成立，但名称偏泛；建议保留“推理增强”这一差异点。",
      },
      summary: "名称可以更精确地指向推理增强与验证器方向。",
      degraded: false,
    },
    suitable: {
      verdict: "SUITABLE",
      changed: true,
      deterministic: { valid: true, unique: true, errors: [], conflicts: [] },
      assessment: {
        verdict: "SUITABLE",
        fit: "GOOD",
        overlap_notes: "与现有领域边界清晰，没有发现同义或上下位包含关系。",
        marketing_risk: "未发现明显营销化风险。",
        suggestions: [],
        summary: "名称清晰、可被检索，且能稳定对应到研究社区。",
      },
      summary: "名称适合作为领域标准名。",
      degraded: false,
    },
    invalid: {
      verdict: "UNSUITABLE",
      changed: true,
      deterministic: {
        valid: false,
        unique: true,
        errors: ["名称不能包含下划线。", "名称不能包含版本号（如 v2）。"],
        conflicts: [],
      },
      assessment: null,
      summary: "请先修正名称格式错误后再保存。",
      degraded: false,
    },
    degraded: {
      verdict: "NEEDS_ADJUSTMENT",
      changed: true,
      deterministic: { valid: true, unique: true, errors: [], conflicts: [] },
      assessment: null,
      summary: "AI 评审暂不可用，仅完成格式与唯一性校验。",
      degraded: true,
    },
  };

  const assistantMarkdown = [
    "## 结构性判断",
    "",
    "三者的关系可以概括为 **“训练范式 → 推理策略 → 协作拓扑”** 的三层结构：",
    "",
    "- **GRPO** 解决的是 RL 训练中价值模型过重的问题，用组内相对奖励替代 critic；",
    "- **MCTS** 更像推理阶段的外层搜索策略，负责在候选路径之间分配预算；",
    "- **多智能体协作拓扑** 则决定多个执行者如何共享状态与评审结果。",
    "",
    "| 层次 | 代表机制 | 当前证据强度 |",
    "| --- | --- | --- |",
    "| 训练 | GRPO / PPO | 已验证事实 |",
    "| 推理 | MCTS / 推理时扩展 | 部分推断 |",
    "| 协作 | 多智能体拓扑 | 早期证据 |",
    "",
    "### 值得持续跟踪的薄弱点",
    "",
    "1. **验证器质量**：推理时扩展的收益高度依赖 verifier 的校准程度；",
    "2. **采样预算**：当前公开数据缺少成本—可靠性的完整曲线；",
    "3. **多智能体一致性**：共享奖励的方差缩减仍缺少统一评测。",
    "",
    "> 结论：GRPO 是训练层的确定性改进，MCTS 与多智能体拓扑仍处于“工程有效、理论待补”的阶段。",
    "",
    "可参考 [DeepSeek-R1 技术报告](https://arxiv.org/abs/2501.12948) 与下面的采样配置示例：",
    "",
    "```python",
    "samples = grpo.sample_group(prompt, group_size=8)",
    "verifier_scores = verifier.rerank(samples)",
    "policy.update(relative_rewards(samples, verifier_scores))",
    "```",
    "",
    "如果你愿意，我可以把这三点整理成图谱候选并提交准入。",
  ].join("\n");

  const briefMarkdown = [
    "已根据当前画布的领域上下文完成检索，以下是要点：",
    "",
    "- 当前领域共有 **12 个实体**、**15 条关系**，其中 2 条为 AI 推断；",
    "- 「推理时计算扩展」是本期最值得优先补全的孤岛节点；",
    "- 若需要，我可以生成一张 `GRAPH_EDIT` 待确认卡片。",
    "",
    "> 本回答基于当前领域的有界投影，未读取系统设置或密钥。",
  ].join("\n");

  const atlasSessions = [
    {
      session_id: "sess_agent_arch",
      title: "多智能体拓扑与推理范式",
      created_at: at(-1, 10, 0),
      updated_at: at(0, 9, 6),
      messages: [
        {
          message_id: 1,
          role: "user",
          content: "帮我梳理 GRPO、MCTS 与多智能体协作拓扑之间的演进关系，并指出值得持续跟踪的薄弱点。",
          kind: "CHAT",
          provider_id: null,
          model_id: null,
          model_display_name: null,
          action: null,
          created_at: at(0, 9, 0),
        },
        {
          message_id: 2,
          role: "assistant",
          content: assistantMarkdown,
          kind: "CHAT",
          provider_id: "deepseek",
          model_id: "deepseek-chat",
          model_display_name: "deepseek-chat",
          action: null,
          created_at: at(0, 9, 1),
        },
        {
          message_id: 3,
          role: "user",
          content:
            "https://arxiv.org/abs/2501.12948 请核验这篇论文里“推理成本下降 40%”的说法，并帮我决定是否入库。",
          kind: "CHAT",
          provider_id: null,
          model_id: null,
          model_display_name: null,
          action: null,
          created_at: at(0, 9, 4),
        },
        {
          message_id: 4,
          role: "assistant",
          content: "已完成事实核查与价值评估，候选知识已创建：",
          kind: "PROPOSAL_RESULT",
          provider_id: "deepseek",
          model_id: "deepseek-chat",
          model_display_name: "deepseek-chat",
          metadata: {
            receipt: {
              status: "CREATED",
              judgment_id: "pj_demo_paper",
              judgment_status: "ACCEPTED",
              item_ids: ["kc_ent_grpo_norm"],
              trust: "FACT",
              web_verification: {
                status: "EVIDENCE_FOUND",
                reference_count: 3,
                evidence_count: 1,
              },
              integration_status: "INTEGRATING",
              message: "候选知识「GRPO 组内归一化」已创建，关系整合正在后台进行。",
            },
          },
          action: null,
          created_at: at(0, 9, 5),
        },
        {
          message_id: 5,
          role: "system",
          content: "候选知识整合预览已生成，可确认加入图谱。",
          kind: "SYSTEM_EVENT",
          provider_id: null,
          model_id: null,
          model_display_name: null,
          metadata: {
            event_type: "KNOWLEDGE_INTEGRATION_READY",
            payload: { item_ids: ["kc_ent_grpo_norm"], item_type: "ENTITY" },
          },
          action: null,
          created_at: at(0, 9, 6),
        },
        {
          message_id: 6,
          role: "user",
          content: "再看一下“神经形态计算与脉冲神经网络”是否值得作为新领域持续跟踪。",
          kind: "CHAT",
          provider_id: null,
          model_id: null,
          model_display_name: null,
          action: null,
          created_at: at(0, 9, 7),
        },
        {
          message_id: 7,
          role: "assistant",
          content: "领域提案已通过查重与类型化判断：",
          kind: "PROPOSAL_RESULT",
          provider_id: "deepseek",
          model_id: "deepseek-chat",
          model_display_name: "deepseek-chat",
          metadata: {
            receipt: {
              status: "CREATED",
              judgment_id: "pj_demo_domain",
              judgment_status: "ACCEPTED",
              candidate_id: "cand-neuromorphic",
              trust: null,
              web_verification: {
                status: "EVIDENCE_FOUND",
                reference_count: 2,
                evidence_count: 1,
              },
              integration_status: null,
              message: "候选领域「神经形态计算与脉冲神经网络」已创建，等待你在候选领域确认。",
            },
          },
          action: null,
          created_at: at(0, 9, 8),
        },
        {
          message_id: 8,
          role: "system",
          content: "领域判断完成：候选领域「神经形态计算与脉冲神经网络」等待确认。",
          kind: "SYSTEM_EVENT",
          provider_id: null,
          model_id: null,
          model_display_name: null,
          metadata: {
            event_type: "PROPOSAL_JUDGMENT_COMPLETED",
            payload: { candidate_id: "cand-neuromorphic" },
          },
          action: null,
          created_at: at(0, 9, 9),
        },
      ],
    },
    {
      session_id: "sess_actions",
      title: "提案与整合确认",
      created_at: at(-1, 14, 0),
      updated_at: at(0, 8, 50),
      messages: [
        {
          message_id: 11,
          role: "user",
          content: "把“推理时计算扩展”相关的三条知识写入图谱前，先给我看整合方案。",
          kind: "CHAT",
          provider_id: null,
          model_id: null,
          model_display_name: null,
          action: null,
          created_at: at(-1, 14, 2),
        },
        {
          message_id: 12,
          role: "assistant",
          content: "候选知识已生成整合方案：",
          kind: "PROPOSAL_RESULT",
          provider_id: "deepseek",
          model_id: "deepseek-reasoner",
          model_display_name: "deepseek-reasoner",
          metadata: {
            receipt: {
              status: "CREATED",
              judgment_id: "pj_demo_graph",
              judgment_status: "ACCEPTED",
              item_ids: ["kc_ent_ttc_router", "kc_rel_2", "kc_ent_verifier"],
              trust: "INFERRED",
              web_verification: {
                status: "SKIPPED_UNCONFIGURED",
                reference_count: 0,
                evidence_count: 0,
              },
              integration_status: "READY",
              message: "3 项候选知识已生成整合方案，请在候选知识中逐项确认。",
            },
          },
          action: null,
          created_at: at(-1, 14, 3),
        },
        {
          message_id: 13,
          role: "system",
          content: "候选知识整合方案已就绪，可直接预览并确认。",
          kind: "SYSTEM_EVENT",
          provider_id: null,
          model_id: null,
          model_display_name: null,
          metadata: {
            event_type: "KNOWLEDGE_INTEGRATION_READY",
            payload: {
              item_ids: ["kc_ent_ttc_router", "kc_rel_2", "kc_ent_verifier"],
              item_type: "ENTITY",
            },
          },
          action: null,
          created_at: at(-1, 14, 4),
        },
        {
          message_id: 14,
          role: "user",
          content: "“世界模型与具身规划”值得单独开一个领域吗？",
          kind: "CHAT",
          provider_id: null,
          model_id: null,
          model_display_name: null,
          action: null,
          created_at: at(0, 8, 10),
        },
        {
          message_id: 15,
          role: "assistant",
          content: "领域判断已转入后台：",
          kind: "PROPOSAL_RESULT",
          provider_id: "deepseek",
          model_id: "deepseek-reasoner",
          model_display_name: "deepseek-reasoner",
          metadata: {
            receipt: {
              status: "JUDGING",
              judgment_id: "pj_demo_neuromorphic",
              judgment_status: "RUNNING",
              trust: null,
              web_verification: {
                status: "EVIDENCE_FOUND",
                reference_count: 4,
                evidence_count: 2,
              },
              integration_status: null,
              message: "判断超时，已在后台继续；完成后可在候选领域查看。",
            },
          },
          action: null,
          created_at: at(0, 8, 11),
        },
        {
          message_id: 16,
          role: "system",
          content: "领域判断仍在后台运行，完成后会在时间线中通知。",
          kind: "SYSTEM_EVENT",
          provider_id: null,
          model_id: null,
          model_display_name: null,
          metadata: {
            event_type: "PROPOSAL_JUDGMENT_PROGRESS",
            payload: {},
          },
          action: null,
          created_at: at(0, 8, 20),
        },
      ],
    },
    {
      session_id: "sess_brief",
      title: "今日简报要点",
      created_at: at(0, 8, 55),
      updated_at: at(0, 9, 10),
      messages: [
        {
          message_id: 21,
          role: "user",
          content: "用三点总结今天的领域变化。",
          kind: "CHAT",
          provider_id: null,
          model_id: null,
          model_display_name: null,
          action: null,
          created_at: at(0, 9, 8),
        },
        {
          message_id: 22,
          role: "assistant",
          content: briefMarkdown,
          kind: "CHAT",
          provider_id: "zai",
          model_id: "glm-4.6",
          model_display_name: "glm-4.6",
          action: null,
          created_at: at(0, 9, 9),
        },
      ],
    },
  ];

  /* ===================== 13. 对外导出 ===================== */

  window.TECHATLAS_MOCK = {
    meta: {
      product: "TechAtlas",
      generated_at: at(0, 9, 30),
      today: TODAY,
      note: "原型演示数据，全部为虚构内容，仅用于展示 UI 组件与状态。",
    },
    governance: governance,
    providers: {
      providers: providers,
      startup_default: { provider_id: "deepseek", model_id: "deepseek-chat" },
      available_models: availableModels,
    },
    embeddingStatus: embeddingStatus,
    remoteModels: remoteModels,
    providerTestScenarios: providerTestScenarios,
    searchTools: { items: searchTools, providers: searchToolProviders },
    sources: sources,
    sourceEvents: sourceEvents,
    domains: domains,
    domainSourceRejections: domainSourceRejections,
    graph: {
      byDomain: {
        "dom-ai-agent": { nodes: aiAgentNodes, edges: aiAgentEdges },
        "dom-embodied": { nodes: embodiedNodes, edges: embodiedEdges },
        "dom-quantum": { nodes: quantumNodes, edges: quantumEdges },
        "dom-snn": { nodes: snnNodes, edges: snnEdges },
        "dom-edge": { nodes: edgeOnlyNodes, edges: [] },
      },
      evidenceByNode: evidenceByNode,
      evidenceByRelation: evidenceByRelation,
      supersededEdgeCounts: { "dom-ai-agent": 1 },
    },
    candidates: candidates,
    candidateSourceRejections: candidateSourceRejections,
    knowledgeCandidates: knowledgeCandidates,
    briefings: {
      summariesByDomain: briefingSummariesByDomain,
      byId: briefingFullById,
    },
    contentChanges: contentChanges,
    toolUsage: toolUsage,
    executionUsage: executionUsage,
    executionRuns: executionRuns,
    ingestionStatus: ingestionStatus,
    atlas: {
      sessions: atlasSessions,
      actions: atlasActions,
      defaultModelKey: "deepseek:deepseek-chat",
      markdownSample: assistantMarkdown,
    },
    domainNameReviewSamples: domainNameReviewSamples,
  };
})();
