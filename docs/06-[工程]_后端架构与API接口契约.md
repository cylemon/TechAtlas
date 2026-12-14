> 契约依据：《01 产品需求规格说明书》《02 系统架构与技术栈选型》《03 领域建模与数据库Schema设计》《04 执行单元编排与业务场景全景》《05 执行单元工作流与Prompt契约》。
>
> 2026-12-11 Phase 7 契约：Atlas 每轮只注入当前领域 `id + name` 与会话历史。工具固定为 4 个：`web_search`、`propose_domain`、`propose_knowledge`、`propose_domain_enrichment`。领域/知识提案先判断后建候选，不创建 Action、不直接写图；领域/知识确认在候选中心完成。`PROPOSAL_RESULT` 回执与 `SYSTEM_EVENT` 系统事件写入会话消息，但不进入模型历史。历史 `INTEL_SUBMISSION` / `GRAPH_EDIT` Action 仅保留只读排空；领域创建与知识写入均不生成 Action。以下旧条目仅作追溯，冲突时以本节和当前代码为准。

> 本轮更新说明：旧 P0–P6 段落仅保留追溯。当前实现以 Phase 7 为准：统一提案管线、候选领域/候选知识中心、知识整合预览、提案回执与系统事件；领域策展、Gatekeeper、投喂 Action、`propose_graph_create` 已删除；候选生命周期只读 `status`。

> **术语说明**：本契约中 `Agent` 仅指 Atlas（模型自主决定下一步与工具调用）；领域侦察、知识抽取、领域判断、知识判断、候选知识整合、信源管理、图谱补全、简报生成、领域画像补齐、名称 AI 评审、向量化均为控制流由确定性代码编排的后台工作流/子流程/模型任务，不是 Agent。执行单元统计区分 `AGENT / WORKFLOW / MODEL_TASK / MODEL_SERVICE`。

## 一、 模型供应商层（LLM & Embedding Provider）

《01 产品需求规格说明书》要求管理多供应商（DeepSeek、Kimi、MiniMax、通义千问、智谱 GLM、硅基流动、Ollama 等），支持 API Key 配置/测试/移除（保存后仍可复测）、服务端点折叠编辑并自动保存、模型勾选、全局启动默认模型，以及内置/自定义模型删除，且密钥仅存本机。后端需要把“配置存储”和“运行时调用”拆开：   

### 1. 统一 Provider 客户端协议与结构化输出契约

Python

```
from typing import AsyncIterator, TypeVar, Type, Optional, List
from pydantic import BaseModel, Field

SchemaT = TypeVar("SchemaT", bound=BaseModel)

class ProviderRuntimeConfig(BaseModel):
    provider_id: str          # 如 "deepseek", "kimi", "ollama"
    provider_type: str        # "openai_compatible" | "ollama" | "custom"
    base_url: str
    api_key: Optional[str] = None  # 本地解密后注入内存，不写日志
    timeout_sec: float = 60.0
    max_retries: int = 2

class ModelCallRequest(BaseModel):
    model: str
    system_prompt: str
    user_prompt: str
    temperature: float = 0.1
    max_tokens: Optional[int] = None

class ModelCallResult(BaseModel):
    raw_text: str
    model: str
    provider_id: str
    latency_ms: int
    prompt_tokens: Optional[int] = None
    completion_tokens: Optional[int] = None

class ModelSelection(BaseModel):
    """显式模型选择；仅 ProviderRouter 消费，具体供应商客户端忽略。"""
    provider_id: str
    model_id: str

class BaseLLMProvider:
    async def generate_text(
        self,
        req: ModelCallRequest,
        *,
        selection: Optional[ModelSelection] = None,
    ) -> ModelCallResult:
        raise NotImplementedError

    async def generate_structured(
        self,
        req: ModelCallRequest,
        schema: Type[SchemaT],
        *,
        selection: Optional[ModelSelection] = None,
    ) -> SchemaT:
        """
        统一结构化输出出口：
        1. 优先走原生 JSON Schema / Structured Output 模式；
        2. 若供应商不支持或返回非 JSON，提取 JSON 块后用 schema.model_validate() 强校验；
        3. 校验失败时携带报错信息自动重试（不超过 max_retries），仍失败则抛 StructuredOutputError。
        """
        raise NotImplementedError

    async def embed(
        self,
        *,
        model: str,
        texts: List[str],
        timeout_sec: Optional[float] = None,
    ) -> List[List[float]]:
        """返回与输入顺序一致的向量；用于实体语义检索、候选聚类与查重"""
        raise NotImplementedError

    async def health_check(
        self,
        model: Optional[str] = None,
        *,
        selection: Optional[ModelSelection] = None,
    ) -> dict:
        """连接测试：返回 {ok, latency_ms, message, remote_models}"""
        raise NotImplementedError

    async def list_models(self) -> Optional[List[str]]:
        """零 token 元数据请求，返回服务端当前在服务中的模型 ID；
        端点不提供模型列表时返回 None"""
        raise NotImplementedError

    async def chat_with_tools(
        self,
        model: str,
        messages: List[dict],
        tools: List[dict],
        temperature: float = 0.2,
        *,
        selection: Optional[ModelSelection] = None,
    ) -> dict:
        """
        原生 Tool Calling 出口（适配 OpenAI-compatible `tools` / `tool_calls` 与 Ollama）：
        返回标准化 {content: Optional[str], tool_calls: List[{id, name, arguments}], finish_reason: str}
        """
        raise NotImplementedError

    async def stream_chat_with_tools(
        self,
        model: str,
        messages: List[dict],
        tools: List[dict],
        temperature: float = 0.2,
        *,
        selection: Optional[ModelSelection] = None,
    ) -> AsyncIterator[dict]:
        """
        流式增量输出，用于Atlas悬浮球 SSE 推送工具调用状态与最终回答。
        厂商专有的 tool_calls 分片由具体客户端内部按 index 拼接，向上只产出
        文本增量与终态 {content, tool_calls, finish_reason, usage}。
        """
        raise NotImplementedError

    async def aclose(self) -> None:
        """释放底层连接池；ProviderRouter 剔除缓存与应用关闭时调用。"""
        raise NotImplementedError
```

具体厂商客户端（`OpenAICompatibleProvider`、`OllamaProvider`）实现该协议，构造时绑定 endpoint 与解密后的 API Key；`ProviderRouter` 同样实现该协议，是 `AtlasRunner` 与后台工作流唯一持有的运行时对象。`selection` 只对 Router 有语义：具体客户端忽略它，Router 用它完成选路（为空时走启动默认回退），并把解析出的 `model_id` 作为 `model` 传给具体客户端；具体客户端只使用传入的 `model` 与自身 endpoint/key。AtlasRunner 与工作流不得直接引用具体厂商类，便于用脚本化 FakeProvider 做单测。ProviderRouter 只负责供应商/模型/密钥/端点/超时/流式与 `tool_calls` 拼接，不决定可见性、确认、编排或汇报；悬浮球与前端不得直接调用 ProviderRouter。

### 2. Provider 路由与本地密钥存储建议

- **统一接入层（`ProviderRouter`，实现与 `BaseLLMProvider` 相同的协议）**：AtlasRunner 与后台工作流只持有 Router 对象，具体厂商客户端由 Router 在首次需要时懒创建并缓存，Atlas 循环运行期间不感知厂商实现。Router 在 lifespan 中创建为进程内单例并挂载 `app.state`，`ProviderService` 的写操作通过 `invalidate` 回调与它连接；HTTP 层通过依赖注入获取同一个实例。
  - **选路解析**：每次调用先经 `ProviderService.resolve_runtime(selection)` 校验并解析目标模型：显式 `provider_id + model_id` 必须属于已连接供应商、`model_kind=CHAT`、已勾选、启用且未删除；缺省时按下文 §3 的“启动默认 → 首个可用勾选模型”回退。解析结果为 `ResolvedRuntime {provider_id, provider_type, model_id, endpoint, timeout_sec, config_revision}`，使用短 DB 会话完成，**严禁在 LLM 调用期间持有事务**。
  - **懒创建与缓存键**：以 `provider_id` 为缓存键（模型 ID 只是每次调用的参数，不参与客户端构造）；命中直接复用同一客户端及其长连接池，未命中才解密密钥并构造具体客户端。同一供应商的多模型切换、多轮工具调用与 $K=3$ 采样因此共享连接，避免反复访问系统凭据管理器。
  - **缓存失效**：仅当影响客户端构造的配置变化时剔除——服务端点变更、API Key 保存/移除、复测保存了新端点；模型勾选、启用/删除、启动默认切换均不需要剔除。缓存条目记录 `config_revision`（端点 + `key_updated_at` + 密钥密文摘要），每次选路解析对比版本兜底；写操作同时主动回调 `router.invalidate(provider_id)`，确保移除密钥后立即从内存清除明文。
  - **并发与关闭**：同一 `provider_id` 的懒创建使用 per-provider `asyncio.Lock` + 双重检查，避免并发重复建连；剔除缓存时关闭旧客户端，进行中的流式请求按引用计数延迟到空闲后关闭；应用关闭时统一 `aclose()` 所有缓存客户端（单进程内缓存，多 worker 时每进程一份属预期）。
  - **连接测试旁路**：`save_key` / `test_provider` 使用临时客户端（可携带未保存密钥或临时端点），有意不进入 Router 缓存，避免敏感临时材料被滞留。
  - **多温度采样**：多温度采样抽取（$K=3$）时，在同一协程或并发池中传入 `temperature=0.1~0.2` 连续调用 `generate_structured(..., HybridExtractionOutput)`。   
- **本地密钥安全**：API Key 使用 AES-GCM 加密后存于本机（主密钥放操作系统凭据管理器，如 Windows 凭据管理器），数据库中不出现明文；后端接口与日志**永远掩码返回**（如 `sk-***abcd`），前端仅在配置密钥时提交一次明文。保存流程为“先测试、通过后加密落库”，失败不写入；已保存密钥仍可随时调用测试接口复测。连接测试统一走后端代理，避免浏览器跨域与密钥暴露。   
- **服务端点自动保存**：端点由前端在失焦/回车时调用 `PATCH /api/v1/providers/{provider_id}` 持久化，不设置独立“修改/保存端点”按钮；端点变更后将供应商标记为 `needs_retest=1`（界面显示“待复测”），直到下一次测试成功；若复测失败则将 `connected` 置 0。   
- **连接测试探测（零 token 模型名校验）**：OpenAI 兼容供应商优先 `GET {endpoint}/models`，该请求仅读取元数据、不产生推理 token；后端解析返回的模型 ID，并逐条比对本地已启用且未删除的模型名（大小写不敏感，Ollama 的 `:latest` 归一），不一致项以 `model_audit.issues` 返回，并基于相似度给出 `suggestion`。模型名不可用只作为配置警告，鉴权与连通性正常时供应商仍保持已连接，避免误伤同一供应商下其他有效模型。端点不提供模型列表时降级为一次 `max_tokens=1` 的最小对话调用，仅证明连通性、明确提示“未能校验模型名称”；Ollama 使用 `GET {endpoint}/api/tags` 并比对本地已安装模型。测试统一走后端代理，返回 `{ok, latency_ms, message, model_audit}`；测试失败不保存密钥，已保存密钥复测失败时保留密文、仅更新连接状态。   
- **本地服务边界**：后端默认仅监听 `127.0.0.1`，CORS 仅允许本地前端源，避免密钥配置面暴露到局域网；接口响应与日志层统一对 `Authorization` 及密钥模式脱敏。   

### 3. 模型勾选与运行时解析

供应商详情与输入框模型选择器共用同一份勾选状态，所有模型地位相等，由全局启动默认模型统一标识：

- **模型勾选（is_selected）**：所有模型地位相等，内置与自定义模型初始均未勾选。用户在供应商详情中勾选后，该模型进入“输入框的模型选择器”；在选择器列表中取消勾选时，模型立即移出列表并同步将供应商详情中的勾选状态置为未勾选。只有**已连接供应商中已勾选、启用且未删除**的模型会出现在 `available_models` 中。   
- **启动默认模型（startup default）**：设置页的“输入框的模型选择器”列出所有可用勾选模型；用户在这些模型中再指定一个全局启动默认模型，存于 `system_configs`（键 `model.startup_default`）。系统启动时Atlas输入框默认选中该模型；运行期间切换模型只更新当前会话状态，不回写启动默认；在设置中更改启动默认也只在下次启动生效，不强制切换当前会话。   
- **回退规则**：启动默认模型被取消勾选、删除、禁用，或其供应商断开时，优先顺延到同一已连接供应商的下一个已勾选模型；若该供应商没有其他已勾选模型，则回退到注册表顺序中最前的可用已勾选模型。若无任何可用模型，Atlas选择器显示未配置状态并阻止发送。   
- **修复时机**：应用启动时，以及勾选/取消勾选、删除/禁用模型、移除密钥、连接测试状态变化等相关写操作后，统一执行一次启动默认重算并落库；`GET /api/v1/providers` 只返回有效值，不产生写副作用。   
- **共享快照**：`GET /api/v1/providers` 同时返回 `available_models`（所有已连接供应商中已勾选的可用模型，含 `is_startup_default` 标记）与有效 `startup_default`。设置页选择器与Atlas选择器共用同一份查询缓存，避免两处各自实现回退规则而漂移。   
- **请求校验**：`/api/v1/atlas/chat` 等接口显式携带 `provider_id + model_id` 时，后端必须校验该模型属于已连接供应商、`model_kind=CHAT`、已勾选、启用且未删除；未显式指定时，ProviderRouter 按“启动默认模型 → 首个可用勾选模型”的顺序解析。`model_override` 统一为 `{ provider_id, model_id }` 或 `null`。后台异步 Job（`run_extraction` / `evolve_domains` 等）优先读取 `system_configs['extraction.background_model']`（若已配置且可用），否则回退到上述全局可用模型解析规则，避免与前台对话模型强耦合。   


## 二、 能力与工具层（Capabilities & Tools）

工作流 1（对话双重校验）依赖外部检索与本地知识库查询；工作流 2 依赖多源采集适配器；工作流 4（孤岛 AI 推理补全）依赖本地图谱上下文与模型推理；工作流 6（领域补全）依赖领域元数据与图谱摘要；工作流 7（简报）依赖业务表投影。所有业务能力统一注册为 Capability；`ToolRegistry` 只向 Atlas 暴露声明为 `AGENT` 触发且效果为 `READ` / `PROPOSE` 的子集，方便后续直接包装成 MCP Tool：

### 1. 能力插件统一契约与注册表（`CapabilitySpec` / `CapabilityRegistry`）

所有业务能力（外部检索、领域/知识提案、领域补全、抽取、孤岛推理补全等）统一实现为能力插件。插件是“实现单元”；只有声明为 `AGENT` 触发且效果为 `READ` / `PROPOSE` 的子集，才由 `ToolRegistry` 导出为模型可调用的工具。

Python

```
class CapabilitySpec(BaseModel):
    name: str
    description: str
    triggers: set[Literal["AGENT", "SCHEDULER", "EVENT", "API"]]
    effect: Literal["READ", "PROPOSE", "WRITE_CONFIRM", "WRITE_AUTO", "SYSTEM"]
    execution: Literal["SYNC", "ASYNC"]
    input_model: Type[BaseModel]
    output_model: Type[BaseModel]
    timeout_sec: float = 60.0
    max_result_chars: int = 4000
    idempotent: bool = True
    ui_renderer: Optional[str] = None

class CapabilityContext(BaseModel):
    session_id: Optional[str] = None
    action_id: Optional[str] = None
    model_selection: Optional[ModelSelection] = None
    # 运行期注入 ProviderRouter、Repository、Settings 等依赖

class Capability:
    spec: CapabilitySpec

    async def run(self, ctx: CapabilityContext, payload: BaseModel) -> BaseModel:
        raise NotImplementedError
```

- **触发方式**：`AGENT` 由 Atlas 循环调用；`SCHEDULER` 由调度器触发；`EVENT` 由领域事件触发；`API` 由前端或内部确定性接口触发。
- **效果等级**：`READ` 只读；`PROPOSE` 允许写审计/生成待确认 action，不写图谱；`WRITE_CONFIRM` 必须用户确认后由 action 执行接口调用；`WRITE_AUTO` 仅允许 `SCHEDULER` / `EVENT` / `API` 触发的确定性后台写入（不得带 `AGENT` 触发）；`SYSTEM` 密钥、配置、迁移、鉴权等，永不暴露给模型。
- **执行模式**：`SYNC` 需在能力超时内返回；`ASYNC` 立即返回 `action_id` / `job_id`，状态通过 action 查询或会话事件回看。
- **超时**：`timeout_sec` 按能力单独配置；`propose_knowledge` 同步判断受 `proposal_judgment_sync_wait_sec` 与整次请求总时限约束。
- **注册表**：`CapabilityRegistry` 在应用启动时注册内置能力，按启用/配置状态过滤；`ToolRegistry` 只取 `AGENT` 且 `effect in {READ, PROPOSE}` 的能力，自动导出 JSON Schema。`WRITE_CONFIRM` 由 ActionService 执行；`WRITE_AUTO` 由 Scheduler/EventBus 执行；`SYSTEM` 只允许内部服务调用。
- **依赖注入**：能力通过 `CapabilityContext` 获取 ProviderRouter、Repository、Settings 等依赖；严禁在 DB 事务内调用 LLM，长任务不得持有请求级会话。

**能力映射（一期目标契约）**：

| 能力 | 触发 | 效果 | 执行 | 说明 |
| --- | --- | --- | --- | --- |
| `search_graph` | `AGENT` | `READ` | `SYNC` | 语义向量召回（余弦相似度）并合并名称/别名命中；返回 `match_type`、`is_inferred`、`is_orphan`。未配置向量模型、索引未建、调用失败或超时时返回 `degraded=true` 与 `mode=name_fallback`，只做名称/别名匹配；结果超预算时截断 |
| `get_entity_neighborhood` | `AGENT` | `READ` | `SYNC` | 返回中心节点、连边、邻接节点与 evidence_links |
| `web_search` | `AGENT` | `READ` | `SYNC` | 已接入 Tavily / SearXNG：读取 `search_tools` 中最新 `CONNECTED` 工具并实时检索；未配置、密钥不可用、超时或响应非法时返回 `degraded=True`；多工具按最近更新时间最多回退 2 个，并共享 `search_timeout_sec` 总预算 |
| `list_domains` | `AGENT` | `READ` | `SYNC` | 返回启用领域 ID/名称/描述，用于解析真实领域 ID；不含密钥、端点、适配器配置或检索工具配置状态 |
| `propose_domain` | `AGENT` | `PROPOSE` | `SYNC` | 输入 `candidate_name`/`user_intent`/`aliases`/`keywords`/`rationale`/`allow_similar`/`similarity_override_reason`。归一化查重 → 对话来源联网核验 → 领域判断；通过后才创建候选领域。返回 `CREATED / EXISTING / SIMILAR_DOMAIN / NEEDS_FIX / JUDGING`，不创建 Action、不写 `seed_domains` |
| `propose_knowledge` | `AGENT` | `PROPOSE` | `SYNC` | 输入领域、`kind=ENTITY/RELATION`、实体或关系结构、可选 `co_proposed_entities`、`user_evidence` 与 `rationale`。归一化 → 联网核验 → 知识判断；通过后创建候选知识并立即入队整合。只有逐字锚定的用户/联网原文才算 FACT；其余为 INFERRED |
| `execute_graph_edit` | `API` | `WRITE_CONFIRM` | `SYNC` | 仅用于排空历史 `GRAPH_EDIT` action 的 `CONFIRM` / `CANCEL`；确认后确定性写入，不调用模型；历史 action 中的新建/更新路径仍可执行；重复确认幂等，取消不写入。新代码不再创建 `GRAPH_EDIT` action |
| `execute_domain_enrichment` | `API` | `WRITE_CONFIRM` | `SYNC` | 仅处理 `DOMAIN_ENRICHMENT` 的 `CONFIRM` / `CANCEL`；确认时在同一事务创建 `background_jobs` 并把 Action 置 `RUNNING`，不在请求内调用模型；`action_id` 唯一索引保证重复确认幂等，取消不建任务 |
| `propose_domain_enrichment` | `AGENT` | `PROPOSE` | `SYNC` | 已接入：校验领域存在且启用，生成 `DOMAIN_ENRICHMENT` action（目标 0–50 节点 / 0–100 关系、用户要求、`AI_INFERRED` 标记）；不做外部检索、不写图谱；确认后由 `execute_domain_enrichment` 创建 Job |
| `patch_graph_entity` / `patch_graph_relation` | `API` | `WRITE_CONFIRM`（直接编辑） | `SYNC` | Inspector 直接编辑单条属性；复用图谱编辑的命名/本体/重复键校验，支持 `expected_updated_at` 冲突检测；写入 `proposed_by=USER_DIRECT`，不新增证据；关系编辑后入队邻域 `RELINK` |
| `fetch_due_sources` | `SCHEDULER` | `WRITE_AUTO` | `ASYNC` | 扫描到期信源，创建/执行 `ingestion_jobs`；去重 upsert `sources`，为绑定领域补建 `source_domain_processing`；不写图谱 |
| `run_extraction` | `SCHEDULER` / `EVENT` | `WRITE_AUTO` | `ASYNC` | 由 `ExtractionScheduler` 消费 `source_domain_processing` 的 `PENDING` 与 `attempts < 3` 的到期 `FAILED` 行，执行领域相关性过滤、内联领域侦察、混合本体 K=3 采样抽取、原文逐字锚定、证据门控判断；通过项写 `PENDING_ADMISSION` 候选并创建整合行，拒绝项只写 `proposal_judgments`；不直接写 `VERIFIED` |
| `domain_scout_content` | `EVENT` | `WRITE_AUTO` | `ASYNC` | 逐篇发现外部技术 × 当前领域：通过原文证据与配额校验后入队 `PROPOSAL_JUDGMENT(origin=SCOUT)`；领域判断通过后才创建候选领域与 `candidate_origin_domains`；不直接写候选卡、不创建领域 |
| `knowledge_extraction` | `EVENT` | `WRITE_AUTO` | `ASYNC` | 与领域侦察同处理行并行：知识抽取实体/关系，经 `KnowledgeJudgeService.evaluate_evidence_gated` 结构与证据校验后写 `PENDING_ADMISSION` + `evidence_links`；拒绝项写判断记录 |
| `proposal_judgment_job` | `EVENT` / `API` | `WRITE_AUTO` | `ASYNC` | `PROPOSAL_JUDGMENT`：承载同步超时后的领域/知识判断与候选重新判断；完成后写入候选/判断记录并发出系统事件；同一目标最多一个活动任务 |
| `knowledge_integration_job` | `EVENT` | `WRITE_AUTO` | `ASYNC` | `KNOWLEDGE_INTEGRATION`：对候选知识生成整合预览，只写 `knowledge_integrations`，不写图谱；失败可重试/仅新增孤岛；确认由 `KnowledgeIntegrationWriter` 在请求事务中执行 |
| `resolve_orphans` | `EVENT` / `SCHEDULER` | `WRITE_AUTO` | `ASYNC` | 工作流 4：已内联 `run_extraction` 提交后对本次新建孤岛执行一次补全；同领域事实图 Top-5 高连通锚点、最多 2 跳、路径连通性与末步锚点校验，写入 `is_inferred=1` 节点/边与 `inference_rationale`，不生成 `evidence_links`；失败保持孤岛且不影响抽取行；能力本身不暴露给 Atlas |
| `source_discovery_job` / `source_audit_job` | `EVENT` / `SCHEDULER` / `API` | `WRITE_AUTO` | `ASYNC` | 已实现（P4）：信源管理消费候选/领域 `source_need`，LLM 仅生成查询计划，确定性代码探测/评分/去重后写 `source_plan_json` 或绑定 `data_sources`/`domain_sources`；周期审计执行解绑/暂停/退役并写 `source_binding_events`；WEB_MONITOR/全局删除人工确认 |
| `domain_profile_job` | 启动内部触发 | `WRITE_AUTO` | `ASYNC` | 仅用于存量领域画像一次性补齐；已移除手动 `POST /domains/{id}/profile`；新领域由候选卡章程直接落库，不再默认入队；进度/结果/重试/取消经 background-jobs API 回看 |
| `graph_bridge_job` | `EVENT` | `WRITE_AUTO` | `ASYNC` | 候选知识接受后确定性入队；图谱补全(BRIDGE) 读取孤岛实体的原文证据与同领域 Top-5 锚点，最多 2 跳，写 `is_inferred=1` 节点/边与 `inference_rationale`，不生成 `evidence_links`；失败保持孤岛 |
| `graph_relink_job` | `EVENT` / `MANUAL` / `SCHEDULE` | `WRITE_AUTO` | `ASYNC` | `GRAPH_BRIDGE(mode=RELINK)`：新建节点、关系变更、画布“重算关系”按钮或周度水位扫描触发；先桥接孤立节点，再按邻域/全域复核所有已验证直接关系（领域根节点边除外）；任意来源的直接边（AI 推断、原文证据、用户确认）都可被更优的两跳路径替代，旧边写 `superseded_*` 不删除；全域单次 12 条并按 `next_offset` 轮转 |
| `domain_enrichment_job` | `EVENT` | `WRITE_AUTO` | `ASYNC` | 已接入：`DOMAIN_ENRICHMENT` action 确认后创建 `background_jobs`；后台调度器读取领域元数据/图谱摘要，LLM 直接生成补全建议，按归一化键与关系端点确定性校验后写入 `is_inferred=1` 实体/关系并附 `inference_rationale`，不生成 `evidence_links`；进度/结果/重试/取消经 background-jobs API 回看 |
| `briefing_agent`（已实现） | `EVENT` / `SCHEDULER` | `WRITE_AUTO` | `SYNC` / `ASYNC` | 事件驱动增量写入 `briefing_entries`：`NEWS` / `SYSTEM` 模板立即写入，知识类条目逐条调用模型、失败降级模板；期号懒创建于 `briefings`，当日 `LIVE`，本地日结束后调度器冻结为 `CLOSED`；启动时与每 5 分钟对账补写；引用白名单校验；`NEWS` / `VERIFIED_FACT` / `CANDIDATE` 进入简报正文，`PENDING` / `SYSTEM` / `AI_INFERRED` 只进入运行观测的内容变更视图。不再创建 `BRIEFING_GENERATION` Job 或 action |
| 密钥/供应商配置/迁移 | `API` | `SYSTEM` | `SYNC` | 仅内部服务与设置界面，永不暴露给模型 |

**运行观测与采集诊断契约（M4）**：

- `GET /api/v1/ops/ingestion-status` 输入 `{ domain_id?, limit?, problems_only? }`；省略领域时返回全局状态，`limit` 最大 50。`problems_only=true` 时 `sources` 只返回异常信源，`limit` 作用于异常项，返回 `issues_truncated`；默认 `false` 时保持返回全部信源并返回 `sources_truncated`。返回 `summary`（信源启停/失败、进行中任务、处理账本计数、`problem_source_count` / `healthy_source_count`、`failed_source_count` / `empty_fetch_source_count` / `stalled_source_count` / `paused_with_error_count`、`retrying_source_count`、`stuck_processing_count`、重试中/已耗尽失败数）、`sources`（名称、适配器类型、启停、最近尝试/成功、最近失败任务、连续失败、连续空结果、错误摘要、调度原因、进行中任务状态、`issue_type` / `issue_severity` / `issue_message`）、`recent_jobs`（最近 3 条抓取任务）与 `failed_processing`（最近 3 条失败处理行及尝试次数/重试时间/错误摘要/`retryable`）。`problems_only=true` 时 `failed_processing` 只返回已耗尽行，自动重试行仅由 `retrying_processing_count` 表达；列表被截断时返回 `failed_processing_truncated`。异常判定仅覆盖仍被调度的信源（ACTIVE 或 PAUSED 且至少绑定一个启用中的领域）；未绑定启用领域的信源只展示调度状态（`schedule_reason=NO_ACTIVE_DOMAIN`），不计入异常。`FETCH_FAILED`（ACTIVE 且连续失败达到 `source_audit_failure_threshold`，默认 3 次，danger；低于阈值只计入 `retrying_source_count`，不进入异常列表）、`EMPTY_FETCH`（ACTIVE 且连续 `source_empty_fetch_alert_threshold` 次成功抓取均未获取到任何条目，默认 3 次，warning）、`STALLED`（ACTIVE、已绑定启用领域、无进行中任务，且最近尝试/创建/绑定时间早于 `max(2 × fetch_interval_sec, 1h)`，warning；新绑定信源获得一个抓取周期的宽限）、`PAUSED_WITH_ERROR`（PAUSED、已绑定启用领域且有错误，warning）；积压超时按 PENDING 超过 30 分钟、RUNNING 超过 `max(extraction_row_timeout_sec + 60s, 10min)` 计数。错误摘要截断，接口不返回 `endpoint_or_query`、`adapter_config`、API Key 或检索工具配置。领域不存在时返回 `found=false`，不抛错。
- `GET /api/v1/ops/execution-usage?days=30` 返回 `{days, since, total_runs, total_tokens, usage_missing_runs, items[], recent_failures[]}`；`items` 包含全部执行单元（含零运行），每项含 `unit_key, display_name, unit_type, group_label, work_unit, role, metrics_available, runs, running, succeeded, degraded, failed, cancelled, success_rate, avg_duration_ms, avg_model_duration_ms, prompt_tokens, completion_tokens, total_tokens, tokens_per_run, tokens_per_success, failed_tokens, token_runs, usage_missing_runs, last_run_at`。成功率分母为成功 + 降级 + 失败，取消与运行中不计入；Token 缺失时对应字段为 `null`。`recent_failures` 返回最近 5 条 `FAILED` / `DEGRADED` 运行。运行观测页支持 `7 / 30 / 90` 天切换。
- 向量化 `MODEL_SERVICE` 已接入运行统计：`ProviderRouter.embed_texts` 每次调用记录一个 `embedding` 运行（批次或查询），记录耗时、状态、供应商/模型与 `llm_calls`；OpenAI 兼容接口返回 `usage` 时记录 Token，Ollama 等不回传时记 `usage_missing`，Token 字段为 `null`，不伪造。向量化仍为 `MODEL_SERVICE`，不包装成 Agent。
- `GET /api/v1/ops/execution-runs` 为执行异常下钻接口：输入 `unit_key?`、`status`（逗号分隔，仅允许 `FAILED` / `DEGRADED`，默认两者）、`days`（默认 30）、`limit`（默认 20，最大 50）；返回 `{days, since, truncated, items[]}`。每项含运行 ID、执行单元、状态、开始/结束时间、耗时、模型耗时、Token、供应商/模型、`run_ref` 与脱敏错误；不返回 Prompt、工具参数、模型输出或用户内容。
- 执行运行由 `execution_runs` 表记录：`unit_key / unit_type`、状态、父运行、触发来源、`run_ref`、时间、模型耗时、Token、LLM 调用数、`usage_missing` 与脱敏错误；不存 Prompt、工具参数、模型输出或用户内容。写入由独立后台队列执行，避免阻塞业务事务；启动时将遗留 `RUNNING` 标记为 `FAILED`；默认留存 90 天。
- `GET /api/v1/ops/tool-usage?days=30` 保留为**内部诊断接口**，不再作为产品界面契约；工具函数名不进入运行观测界面。
- `GET /api/v1/ops/content-changes` 为运行观测的“内容变更”只读投影：输入 `domain_id?`、`kind?`（逗号分隔，仅允许 `PENDING` / `SYSTEM` / `AI_INFERRED`，默认三者）、`days`（默认 30，最大 365）、`status?`、`limit`（默认 100，最大 500）与 `offset`；返回 `{changes, total, has_more, next_offset, days, kinds}`。`changes` 每项含 `change_id, entry_id, seq, briefing_id, briefing_date, domain_id, domain_name, kind, factuality, title, text, citation, citation_entry, target_type, target_id, occurred_at, created_at, status, payload`；不提供确认、重试或修改操作，确认入口仍在领域演化与 Action 卡片。整期删除会级联移除该系统变更记录，v1 接受该取舍。
- 工具调用由 `ToolRegistry` 记录到 `atlas_tool_usage`：仅工具名、`ok`、`degraded`、`duration_ms`、截断错误、会话 ID 与时间；不存参数、工具结果或用户内容。执行类 `execute_*` action 不计入 Atlas 工具使用率。
- 采集诊断与执行单元工作量均展示在侧边栏独立「运行观测」页；分组为前台 Agent / 后台工作流 / Atlas 子流程 / 其他模型调用。运行观测页采集诊断固定请求 `problems_only=true`，只渲染异常，不渲染正常信源与成功任务；`ingestion_status` 已从 Atlas 工具清单移除。

**向量检索与实体向量契约**：

- **配置**：设置页从已连接供应商的已启用、未删除且 `model_kind=EMBEDDING` 的模型中选择向量模型；供应商与语言模型共用同一目录、密钥和端点，不单独建立供应商卡片。不要求该模型被勾选为对话模型，也不影响启动默认模型；`CHAT` 模型不能用于向量检索。`GET /api/v1/embedding` 返回 `{ configured, provider_id, model_id, provider_name, dimension, indexed_entity_count, total_entity_count, pending_entity_count, last_indexed_at, last_error }`；`PUT` 请求体 `{ provider_id, model_id }`，校验通过后保存到 `system_configs` 的 `embedding.model` 并唤醒索引器；`DELETE` 清空配置、索引状态、全部 `entity_embeddings` 与候选领域向量缓存。
- **索引**：`EmbeddingIndexScheduler` 启动后立即运行，并按 `embedding_index_interval_sec`（默认 60 秒）轮询；实体文本由名称、别名、类型与自定义定义确定性拼接，`source_text_hash` 或所选 `(provider_id, model_id)` 变化时重建；单批 `embedding_index_batch_size`（默认 16）、单轮最多 `embedding_index_max_per_tick`（默认 200）。向量归一化为单位向量后以 JSON 存入 `entity_embeddings`；失败写入 `embedding.last_error`，不阻塞抽取或抓取调度。
- **查询**：`search_graph` 先获取查询向量（查询预算为 `min(embedding_timeout_sec, 10s)`），读取当前模型向量计算余弦相似度，阈值 0.2；再合并名称/别名命中，按分数取 `top_k`。每条结果返回 `match_type`（`vector` / `name`）、`is_inferred`、`is_orphan`。未配置、索引为空、调用失败或超时返回 `degraded=true` 与 `mode=name_fallback`；结果超出 3600 字符预算时截断并返回 `truncated=true`。查询 embedding 不写库，向量索引写入仅由后台调度器完成，保持该能力为 `READ`。索引最终一致：本轮索引完成前的新建/修改实体仍可通过名称/别名命中，语义召回在下一轮索引后生效。
- **下游复用**：领域侦察缓存候选名称向量到 `candidate_domain_pool.embedding_*`，领域签名向量缓存到 `domain_embeddings`；语义相似只写入 `duplicate_hints`/返回提示，不自动合并、不改名；精确归一化键/别名命中才复用既有对象。无模型或调用失败时退回纯确定性查重。知识提案与图谱搜索复用同一向量模型；候选/领域语义近邻只写入 `duplicate_hints`，不自动合并。
- **隐私边界**：向量化会将实体名称/别名/类型/自定义定义、候选名称，以及知识提案/图谱搜索查询词发送给用户配置的供应商；不发送 API Key、密钥或本地文件路径。向量仅存于本地 SQLite，不进入 API 响应或提示词。

### 2. 外部联网与学术检索能力（`web_search`）

Python

```
class SearchQuery(BaseModel):
    query: str
    max_results: int = 5
    include_domains: Optional[List[str]] = None  # 可选限定 arXiv / 权威技术站点

class SearchEvidenceItem(BaseModel):
    title: str
    url: str
    snippet: str
    published_at: Optional[str] = None
    source_type: str = "web"  # "web" | "arxiv" | "semantic_scholar"

class SearchResponse(BaseModel):
    provider: str             # "tavily" | "searxng" | "arxiv_api" | "mock"
    items: List[SearchEvidenceItem] = Field(default_factory=list)
    degraded: bool = False    # 检索超时/无 Key 降级时置 True
    error_message: Optional[str] = None
```

- **降级约定**：当外部搜索引擎未配置 Key 或请求超时时，返回 `degraded=True` 与空/局部结果，不拖垮主流程；工作流 1 据此可将 `fact_check_verdict` 置为 `UNVERIFIED`。   
- **配置边界**：Tavily 等搜索 API **不属于 `data_sources` 采集信源通道**，由独立的“检索与核验”工具配置管理（供应商、端点、加密 API Key、连接测试）；其返回的权威网页可在事实核查通过后落成 `sources(WEB_PAGE)` 进入证据链。   

### 3. 本地图谱检索能力（`search_graph` / `get_entity_neighborhood`）

Python

```
class GraphHitItem(BaseModel):
    entity_id: str
    name: str
    entity_type: str
    domain_id: str
    status: str
    similarity_score: float = Field(ge=0.0, le=1.0)
    match_type: Literal["vector", "name"]  # 实际命中方式
    degree: int = 0  # 当前邻接边数量，用于孤岛推理补全时挑高连通度锚点
    confidence_score: float = 0.0
    is_inferred: bool = False
    is_orphan: bool = False

class LocalGraphTool:
    async def search_similar_entities(
        self, query_text: str, domain_id: Optional[str] = None, top_k: int = 5
    ) -> List[GraphHitItem]:
        """结合向量相似度 + 名称/别名匹配召回相似节点（用于查重与锚点召回）"""
        raise NotImplementedError

    async def get_entity_neighborhood(self, entity_id: str, hops: int = 1) -> dict:
        """返回中心节点、直接/推断连边、邻接节点及 evidence_links 溯源信息"""
        raise NotImplementedError
```

> `search_graph` 能力封装 `LocalGraphTool.search_similar_entities`；`get_entity_neighborhood` 能力直接对应同名方法。语义检索读取当前向量模型的 `entity_embeddings`；未配置、索引未建或调用失败时降级为名称/别名匹配并标记 `degraded`。

### 4. 采集适配器统一协议（`BaseSourceAdapter`）

Python

```
class RawItem(BaseModel):
    external_id: Optional[str] = None
    title: str
    url: Optional[str] = None
    published_at: Optional[str] = None
    raw_excerpt: str
    raw_content_hash: str  # SHA-256(title + raw_excerpt) 用于幂等去重

class RawItemEnvelope(BaseModel):
    data_source_id: str       # 对应 data_sources.id，落库为 sources.channel_id
    source_kind: str          # 直接取 data_sources.adapter_type，与 sources.source_kind 共用 SourceKind 枚举
    item: RawItem

class BaseSourceAdapter:
    adapter_type: str  # ARXIV | SEMANTIC_SCHOLAR | RSS_ATOM | GITHUB_TOPIC | WEB_MONITOR

    async def fetch(self, source_config: dict) -> List[RawItem]:
        """抓取并标准化为 RawItem；单源异常由抓取任务捕获并写入 ingestion_jobs.error_message 与 data_sources.last_error"""
        raise NotImplementedError
```

> 调度器落 `sources` 后，为当前信源绑定且尚未处理的激活领域 upsert `source_domain_processing`；`run_extraction` 以 `(evidence_source_id, domain_id)` 处理行为单位消费。用户确认知识提案时，逐字证据来源写入 `sources` / `evidence_links`；不再有投喂处理行。

**适配器配置 Schema**：`adapter_config_json` 按 `adapter_type` 使用强类型模型，禁止只存无类型 dict；`endpoint_or_query` 按下表保存入口、查询表达式或 topic/repo，结构化参数与抽取规则放 `adapter_config_json`，UI 按类型渲染对应字段。

| adapter_type | `endpoint_or_query` | `adapter_config` 关键字段 | 默认/限制与说明 |
| --- | --- | --- | --- |
| `ARXIV` | arXiv `search_query` 表达式（如 `cat:cs.AI OR cat:cs.RO`，不接受完整 URL） | `categories?: string[]`、`max_results?: int`、`sort_by?: "submittedDate" \| "relevance"` | `max_results` 默认 50（1..200）；`sort_by` 默认 `submittedDate`；`categories` 作为额外 `cat:` 条件；固定 `export.arxiv.org` API；已实现 |
| `SEMANTIC_SCHOLAR` | 检索查询词（不接受完整 URL） | `fields?: string[]`、`max_results?: int` | `fields` 默认 `title,abstract,url,publicationDate,externalIds`，空数组回退默认；`max_results` 默认 50（1..100）；固定公共 Graph API 基址；无 Key；已实现 |
| `RSS_ATOM` | 订阅源 URL | `include_keywords?: string[]`、`exclude_keywords?: string[]` | 关键词匹配 `title + raw_excerpt`，大小写不敏感；include 任一命中，exclude 任一命中即排除；已实现 |
| `GITHUB_TOPIC` | repo 模式为 `owner/repo`；topic 模式为 topic 名 | `kind: "repo" \| "topic"`、`events?: ("release" \| "commit" \| "issue")[]` | `kind` 默认 `repo`，`events` 默认 `["release"]` 且至少一项；repo 的 release 用 `releases.atom`，commit/issue 用 REST + 固定最近 7 天 `since` 窗口，每类单次最多 50；topic 模式经 Search API 取最近更新的 10 个仓库并各取最新 release，仅允许 release 事件；仅公开仓库，无 Token；已实现 |
| `WEB_MONITOR` | 页面 URL | `format: "css" \| "xpath"`、`item_selector: string`、`title_selector?: string`、`link_selector?: string`、`content_selector?: string`、`include_keywords?: string[]`、`exclude_keywords?: string[]` | `item_selector` 必填；选择器在保存时校验语法；单次最多 50；仅静态 HTML；相对链接基于最终页面 URL（含重定向）解析，仅保留合法 http(s) 链接；无链接时 `url`/`external_id` 为空，按 hash 去重；已实现 |

**适配器通用规则**：

- 单适配器超时 30 秒；空结果视为成功并计入 `consecutive_empty_fetches`（供采集诊断使用）；`raw_content_hash = SHA-256(title + raw_excerpt)`；单条解析失败跳过并记录应用日志，适配器级异常使当前 `ingestion_jobs` 置 `FAILED`。
- `adapter_config_json` 不存密钥；设置页五类适配器全部开放；需要鉴权的适配器后续接入加密凭据存储，不得把 token 写入 `adapter_config`。
- 实现说明：Semantic Scholar 使用公共 Graph API，429 转为可读限流错误；GitHub repo 模式的 Release 走 `releases.atom`，Commit/Issue 走免鉴权 REST，Topic 模式先经 Search API 定位仓库再读取最新 Release，403/429 区分公共速率限制与仓库拒绝访问；网页监控使用 `lxml` + `cssselect`，CSS/XPath 选择器保存时预校验，抽取链接仅接受 http(s)。三者均不读取或保存凭据，失败写入当前 `ingestion_jobs.error_message` 与 `data_sources.last_error`。

**调度抓取 Job（`fetch_due_sources`）**：以 `SCHEDULER / WRITE_AUTO / ASYNC` 注册，只筛选 `status='ACTIVE'` 且至少绑定一个激活领域的信源；到期条件为 `last_attempt_at IS NULL` 或 `now - last_attempt_at >= retry_delay`，其中 `retry_delay = consecutive_failures > 0 ? min(fetch_interval_sec, 300s × 2^(consecutive_failures-1)) : fetch_interval_sec`。为每个到期信源创建 `trigger_source='SCHEDULER'` 的 `ingestion_jobs`；同源已有 `PENDING`/`RUNNING` 任务时跳过。任务进入 `RUNNING` 后逐源调用适配器，按去重 upsert 规则写 `sources`；`sources` upsert 与处理行补建/重置在同一短事务内完成；每次抓取返回的每个 `RawItem`（含哈希未变的重复条目）都为当前信源绑定且未处理的激活领域 upsert `source_domain_processing`，内容哈希变化时额外重置当前信源绑定领域的已有处理行。`run_extraction` 消费 `PENDING` 与 `attempts < 3` 的到期 `FAILED` 行。单源异常写 `job.error_message`、`data_sources.last_error` 并递增 `consecutive_failures`，不阻断其他信源。应用启动时将遗留 `RUNNING` 任务置回 `PENDING`。

### 5. ToolRegistry 与 AtlasRunner 契约

为支撑 `/api/v1/atlas/chat` 的统一 Atlas 对话与未来 Phase 2 能力扩展，在 `capabilities/` 与 `workflows/` 之上提供 `ToolRegistry` 与 `AtlasRunner`：

- **`ToolRegistry`**：从 `CapabilityRegistry` 中筛选 `AGENT` 触发且 `effect in {READ, PROPOSE}` 的能力，将其 Pydantic 入参模型自动导出为 OpenAI 兼容 `tools` JSON Schema；执行前再次校验效果等级，统一拦截异常、超时与结果截断。未知工具名、JSON 参数非法、超时与异常都转换为结构化 `tool` 错误消息（`degraded=True`），绝不向循环外抛出。
- **`AtlasRunner`**：只依赖 `BaseLLMProvider` 协议（运行期注入 `ProviderRouter`），以异步生成器 `run(...) -> AsyncIterator[AtlasEvent]` 输出事件，便于 SSE 转发与脚本化 FakeProvider 单测。Atlas 与后台 Job 统一为执行单元 Profile（Persona + Trigger + 工具白名单 + 模型策略 + 可见范围），共用同一 ProviderRouter、密钥库与数据库。
  - **状态**：维护单次请求的 `messages`（system + 从 `atlas_messages` 加载的有界 CHAT 历史 + 最近 action 摘要 + 当前问题 + 工具消息）；运行期状态不跨请求保存，服务端只持久化用户消息、最终助手回答与 action 卡片。
  - **步骤语义**：`max_steps` 为 LLM 调用上限（默认 6）。允许工具时，前 `max_steps - 1` 步携带工具；最后一步强制 `tools=[]` / `tool_choice="none"`，确保预算耗尽时仍产出文本回答，而不是停在“只有 tool_calls、没有回答”的状态。
  - **本轮意图门控**：`run(..., allow_tools=...)` 支持对本轮关闭工具。`/atlas/chat` 先用确定性规则识别纯问候/寒暄/确认类输入（`app/workflows/intent.py`），命中时 `allow_tools=False` 并在 System Prompt 末尾追加“本轮意图”指令；此时全程 `tools=[]`，即使厂商仍返回 `tool_calls` 也不执行能力。带任务内容的复合输入不触发门控，仍由模型按 Intent Routing 自主选择能力。
  - **流式工具调用**：厂商 SSE 的 `tool_calls` 分片由具体客户端内部按 index 拼接，Router 向上只产出文本增量与终态 `{content, tool_calls, finish_reason, usage}`；AtlasRunner 不解析任何厂商专有事件格式。
  - **能力执行**：READ 能力可并发执行；PROPOSE 能力串行执行并生成 `atlas_actions`（默认 `AWAITING_CONFIRMATION`），返回 `action_id` 与模型可见摘要，完整结构化结果写入 `atlas_actions.result_json`，不整段回填模型上下文。`WRITE_CONFIRM` / `WRITE_AUTO` / `SYSTEM` 能力不在模型工具列表中，模型无法直接调用；写操作只能由 action 执行接口触发。工具结果按 `tool_call_id` 截断到单条 4k / 合计 16k 字符预算后回填，防止上下文膨胀。
  - **动作事件**：PROPOSE 能力完成后推送 `action.proposed {action_id, action_type, status, title, summary, options, action}`；`action` 为持久化后的完整快照（含 `result.claim_details` / `result.web_evidence` / `result.options`），前端直接渲染 action 卡片；完整结构化结果仍写入 `atlas_actions.result_json`，可再通过 `GET /api/v1/atlas/actions/{action_id}` 获取。
  - **超时与取消**：单次 LLM 调用时限（如 120s）、整次请求总时限（如 180s）、单能力独立超时；客户端断开 SSE 时取消循环、取消在途 READ/PROPOSE 执行并关闭上游流。
  - **SSE 事件**：`session.created {session_id, title}`、`answer.delta {text}`、`tool.start {tool_call_id, tool_name}`、`tool.end {tool_call_id, tool_name, status, degraded, duration_ms, action_id?}`、`action.proposed {...}`、`answer.completed {message_id, model, usage?}`、`error {code, message}`；事件负载沿用统一响应包字段 `data`。`answer.completed` 仅在助手消息成功落库后发送；落库失败则发送 `error` 且不发送 `answer.completed`，前端将当前回答标记为未保存。

## 三、 前后端核心接口契约（REST + SSE）

前端包含领域/信源管理、全局“Atlas”Atlas 对话与动作确认、知识图谱画布、科技风向（简报）、运行观测、系统设置六块核心交互。建议后端统一响应包格式：   

JSON

```
{
  "code": 0,
  "message": "ok",
  "data": {}
}
```

### 1. 全局“Atlas”悬浮球：统一 Atlas 对话与动作确认

- **`POST /api/v1/atlas/chat`**（Atlas 统一对话入口，SSE 流式输出）
  - **请求体**：`{ "session_id": "sess_1" | null, "message": "...", "domain_id": "dom_agent", "model_override": { "provider_id": "deepseek", "model_id": "deepseek-chat" } }`
  - **行为**：Atlas 先按首次请求创建/恢复会话，注入 System Prompt、会话历史与当前领域 `id + name`，再进入 AtlasRunner 受控循环。纯社交输入由确定性规则直接回复并禁用工具；其余轮次由模型判断意图：一般问答直接回答，页面可见信息只给页面指引，不调用只读工具；动作意图按需调用 `web_search`（仅显式外部核验）/ `propose_domain` / `propose_knowledge` / `propose_domain_enrichment`。请求体可选 `domain_id`（图谱页或领域演化页知识子页传入）；后端只注入该领域身份，不注入节点、统计、动态或待办。图谱/领域写入不直接执行，而是生成 `atlas_actions` 并等待用户在 action 卡片确认。**新增领域**：`propose_domain` 先做名称/别名硬查重与语义重复提示；返回 `EXISTING_*` 时不得声称已创建，返回 `SIMILAR_*` 时必须先询问用户，用户明确坚持后才带 `allow_similar=true` 与理由重试。判断通过后创建候选领域，不创建 `seed_domains`、不生成 Action。**新增知识**：`propose_knowledge` 先解析目标领域并判断；证据可选，只有逐字锚定成功才算事实；通过后创建候选知识并自动入队整合。`model_override` 仅作用于本次请求/当前会话，后端不会将其写回启动默认配置；省略时按模型勾选与启动默认规则解析。
  - **会话持久化**：`session_id` 为空时创建 `atlas_sessions` 并在首个 SSE 事件 `session.created {session_id, title}` 下发；请求受理后写入用户消息，最终回答完成后写入助手消息（含 provider/model 快照）。上下文取该会话最近 20 条 / 32KB CHAT 消息（含失败轮次遗留的用户消息）；流式增量、tool 消息与 system prompt 不落库。同一会话同时只允许一个进行中的 `/atlas/chat`，重复请求返回 409；`session_id` 不存在（含已被删除）时返回 404，前端应重置为新会话。
  - **最小上下文**：每轮只读取会话历史与当前领域 `id + name`（约一行）。不注入领域地图、节点索引、近 24h 动态、待办或最近动作摘要；页面可见信息由前端页面展示。动作工具接受领域/实体名称，由后端内部解析真实 ID；解析失败返回 `NOT_FOUND` / `AMBIGUOUS` 候选，不虚构 ID。
  - **SSE 事件**：`session.created {session_id, title}`、`answer.delta {text}`、`tool.start {tool_call_id, tool_name}`、`tool.end {tool_call_id, tool_name, status, degraded, duration_ms, action_id?}`、`proposal.created {status, judgment_id, candidate_id?, item_ids, trust, web_verification, integration_status, message, tool_name, message_id?}`、`action.proposed {action_id, ...}`、`answer.completed {message_id, model, usage?}`、`error {code, message}`。`proposal.created` 持久化为 `role=assistant, kind=PROPOSAL_RESULT`；后台判断/整合完成写入 `role=system, kind=SYSTEM_EVENT`。两者都不进入模型历史。`propose_domain_enrichment` 仍返回 action；`propose_domain` / `propose_knowledge` 只返回提案回执。
  - **语音适配**：语音不新增独立会话接口；ASR 结果作为普通用户消息提交 `/atlas/chat`，TTS 由前端对最终回答播报；首版不实现语音写入，所有写操作仍需屏幕 Action 卡片确认。
- **`GET /api/v1/atlas/actions/{action_id}`**（获取 action 卡片详情）
  - **响应 `data`**：`{ "action_id": "act_1", "action_type": "DOMAIN_ENRICHMENT", "status": "AWAITING_CONFIRMATION", "options": ["CONFIRM", "CANCEL"], "input": {...}, "result": {...}, "progress": null, "job_id": null, "job_status": null, "fact_check_record_id": null, "created_at": "...", "updated_at": "..." }`；`job_id` / `progress` / `job_status` 从 action 结果同步。历史 Action 仅保留读取，`INTEL_SUBMISSION` 执行接口已删除。
  - `GRAPH_EDIT` / `DOMAIN_ENRICHMENT` 的 `options` 为 `["CONFIRM", "CANCEL"]`；`DOMAIN_REVISION` / `DOMAIN_METADATA_EDIT` / `BRIEFING_GENERATION` 仅 legacy 审计展示。
- **`GET /api/v1/atlas/actions/pending`**（跨会话待确认动作）
  - **Query**：`limit`（默认 50，最大 200）。
  - **响应 `data`**：`{ "items": [{ "action_id": "act_1", "action_type": "GRAPH_EDIT", "status": "AWAITING_CONFIRMATION", "summary": "...", "session_id": "sess_1", "session_title": "...", "created_at": "...", "updated_at": "..." }], "total": 1 }`；只返回 `AWAITING_CONFIRMATION`，按创建时间倒序。用于悬浮球角标与面板待确认托盘；点击条目加载对应会话并定位卡片。路由需声明在 `/actions/{action_id}` 之前。
- **`POST /api/v1/atlas/actions/{action_id}/execute`**（用户确认后执行写能力）
  - **请求体**：`{ "decision": "CONFIRM | CANCEL", "corrected_text": null, "active_domain_ids": null }`。当前执行分支仅 `DOMAIN_ENRICHMENT`，历史 `GRAPH_EDIT` 可排空；`INTEL_SUBMISSION` 与未知类型返回 422。
  - **行为**：仅在 action 为 `AWAITING_CONFIRMATION` 时执行；`SKIP` 置 `CANCELLED` 并将 `fact_check_records.decision_action` 置 `SKIPPED`，不要求目标领域；`CONFIRM_INGEST` / `CONFIRM_CORRECTED` / `FORCED_INGEST` 必须提供至少一个启用目标领域（由 `active_domain_ids` 覆盖或使用 action 初始值），否则 422「请至少选择一个目标领域」。执行时校验目标领域存在且启用，创建 `sources(USER_DIALOGUE)`（含 `raw_content_hash`）、为最终目标领域创建 `source_domain_processing` 行、更新 `fact_check_records` 决策值、置 `COMPLETED`；处理行由后台 `run_extraction` 调度器异步消费。`action.result` 返回 `target_domain_ids`、`domain_selection_changed`、`domain_selection_note`、`extraction_status="QUEUED"` 与 `processing_domain_ids`；目标领域均已处理时为 `ALREADY_PROCESSED`。相同文本复用既有 `sources(USER_DIALOGUE)`。前端刷新卡片；已完成幂等；不存在 404；执行中 409。该接口不经过模型。
  - **`GRAPH_EDIT` 动作**：请求体为 `{ "decision": "CONFIRM" | "CANCEL" }`。新 action 只允许新建单个实体或单条关系；已有实体/关系属性修改直接走 Inspector PATCH。确认后由确定性代码写入，不调用模型；执行时重新校验领域归属、实体/关系唯一键与自定义类型必填字段；新建项写入 `is_inferred=1` 与 `inference_rationale`，不生成 `evidence_links`；新建实体可带 `GRAPH_BRIDGE` 关系预览并应用。历史 action 中的更新路径仍可执行以保证兼容。`DOMAIN_REVISION` / `DOMAIN_METADATA_EDIT` / `BRIEFING_GENERATION` 仅审计展示，执行接口返回 422。已完成动作重复确认幂等。Action `result` 包含 `operation_label`、`target_domain_name`、`target_name`、`changes`、`write_marker` / `write_marker_label`、`evidence_note`、`rationale`、`applied` 与 `preview_*` 字段。
  - **`DOMAIN_ENRICHMENT` 动作**：请求体为 `{ "decision": "CONFIRM" | "CANCEL" }`。确认后不调用模型，只确定性创建 `background_jobs(job_type='DOMAIN_ENRICHMENT', action_id)` 并返回 `job_id`；Job 由 LLM 直接生成补全建议，写入 `is_inferred=1` 的实体/关系并附 `inference_rationale`，不生成 `evidence_links`；新增数量取 action 输入中的用户指定值作为目标值（去重与冲突过滤后实际写入可能更少），未指定时由 Job 决定。进度与结果写回 action/job，重复确认幂等。
  - **`BRIEFING_GENERATION` 动作（已废弃）**：仅保留历史 action 的审计展示；不再创建新 action，执行入口返回已废弃，不再产生 `BRIEFING_JOB_BUSY` / `BRIEFING_ALREADY_EXISTS`。简报改为事件驱动写入 `briefing_entries`，无需用户确认。
  - **响应 `data`**：`{ "action_id": "act_1", "status": "RUNNING | COMPLETED | CANCELLED", "job_id": "job_1" | null, "progress": {...} | null }`；`DOMAIN_ENRICHMENT` / `BRIEFING_GENERATION` 确认后返回 `job_id`，前端据此轮询 Action 或 `GET /background-jobs/{job_id}`。
- **`GET /api/v1/background-jobs/{job_id}`**（长任务进度与结果）
  - **响应 `data`**：`{ "job_id": "job_1", "job_type": "DOMAIN_PROFILE | DOMAIN_ENRICHMENT | DOMAIN_REFRESH | SOURCE_DISCOVERY | SOURCE_AUDIT | GRAPH_BRIDGE | PROPOSAL_JUDGMENT | KNOWLEDGE_INTEGRATION", "status": "PENDING | RUNNING | COMPLETED | FAILED | CANCELLED", "trigger_source": "SYSTEM | SCHEDULER | MANUAL | EVENT", "action_id": "act_1" | null, "domain_id": "dom_1" | null, "candidate_id": "cand_1" | null, "pending_item_id": "ent_1" | null, "progress": {...}, "result": {...} | null, "error_message": null, "created_at": "...", "started_at": null, "finished_at": null }`；不存在返回 404 `JOB_NOT_FOUND`。
  - `DOMAIN_ENRICHMENT` 的 `progress.stage` 为 `QUEUED / GENERATING / VALIDATING / WRITING / COMPLETED / FAILED / CANCELLED`；`result` 包含 `added_entities`、`added_relations`、`duplicates_count`、`conflicts_count`、`orphans_pending`、`orphan_resolution` 及最多 10 条 `duplicates` / `conflicts` 明细。
  - `BRIEFING_GENERATION`（历史）仅用于读取旧 Job；不再创建新任务。旧 `result` 中的 `skipped`、`reason`（`EMPTY_WINDOW` / `BRIEFING_EXISTS`）、`briefing_id`、`briefing_date`、`domain_name`、`generated_by_model` 与投影计数保持可读。新简报不通过 Job 写入。
  - `DOMAIN_PROFILE` 复用 `QUEUED / GENERATING / VALIDATING / WRITING / COMPLETED / FAILED / CANCELLED`；`result` 包含 `description`、`keywords`、`core_questions` 与 `rationale`。该任务无关联 Action，成功后前端通过领域响应的 `profile_job` 与自动轮询感知；失败不改变领域现有画像。仅用于存量领域启动时一次性补齐。
  - `GRAPH_BRIDGE` 的阶段为 `QUEUED / BRIDGING / RELINKING / REVIEWING / COMPLETED / FAILED / CANCELLED`；`result` 复用孤岛补全统计（`attempted` / `resolved` / `kept` / `invalid` / `failed` / `no_anchor` / `created_entities` / `created_relations`）。`mode=RELINK` 时额外包含 `scope`、`examined`、`replaced`、`kept`、`invalid`、`failed`、`truncated`、`offset`、`next_offset` 与 `bridge`。该任务无关联 Action，由候选知识、关系变更、手动重算或周度水位扫描创建。
  - `PROPOSAL_JUDGMENT` 的结果包含 `judgment_id`、`candidate_id`/`item_ids` 与回执；`KNOWLEDGE_INTEGRATION` 的结果包含 `item_id`、预览计数与 warnings。任务完成/失败会写入来源会话的系统事件；旧 `DOMAIN_CURATION` 仅历史读取，启动时取消遗留活动任务。
  - `SOURCE_DISCOVERY` / `SOURCE_AUDIT` 的阶段为 `QUEUED / DISCOVERING / VALIDATING / WRITING / COMPLETED / FAILED / CANCELLED`；`result` 包含 `source_plan` / `actions`、绑定/解绑/暂停计数、失败原因与审计事件 ID。`SOURCE_DISCOVERY` 可写候选卡信源方案或正式领域绑定；`SOURCE_AUDIT` 只执行受控绑定/解绑/暂停/退役，不删除全局信源。
  - `DOMAIN_REFRESH` 的 `progress.stage` 为 `QUEUED / FETCHING / ANALYZING / COMPLETED / FAILED / CANCELLED`；`result` 包含 `sources` 明细、`sources_fetched` / `sources_failed`、`raw_item_count` / `new_source_count` / `dispatched_count`、`requeued_failed_count`、`analysis_processed` / `analysis_done` / `analysis_skipped` / `analysis_failed`、`entities_created` / `relations_created`、`pending_entity_count` / `pending_relation_count` / `pending_processing_count` / `failed_processing_count` 与去重后的 `failure_messages`。该任务无关联 Action，前端通过领域响应的 `refresh_job` 与自动轮询感知；失败原因写入 `error_message`。
  - **`POST /api/v1/background-jobs/{job_id}/retry`**：仅 `FAILED` 任务可重试，置 `PENDING` 并清空错误/结果；Action 同步回到 `RUNNING`。
  - **`POST /api/v1/background-jobs/{job_id}/cancel`**：`PENDING` / `RUNNING` / `FAILED` 可取消，置 `CANCELLED`；`COMPLETED` 返回 409。任务执行器在每次阶段推进与写入前检查状态，已取消任务不再落库。
- **`GET /api/v1/atlas/sessions`**（历史会话列表）
  - **Query**：`limit`（默认 50，最大 200）。
  - **响应 `data`**：`{ "sessions": [{ "session_id": "sess_1", "title": "...", "created_at": "...", "updated_at": "..." }] }`；仅返回已发生过对话的会话，按 `updated_at` 倒序。
- **`GET /api/v1/atlas/sessions/{session_id}`**（恢复历史会话上下文）
  - **响应 `data`**：`{ "session": {...}, "messages": [...] }`；消息 `kind` 为 `CHAT / ACTION / PROPOSAL_RESULT / SYSTEM_EVENT`，每条包含 `metadata` 字典。`PROPOSAL_RESULT.metadata.receipt` 保存提案回执，`SYSTEM_EVENT.metadata` 保存 `event_type` 与 `payload`；`role=system` 的事件不会进入模型历史。
- **`DELETE /api/v1/atlas/sessions/{session_id}`**（删除单条历史会话）
  - **行为**：硬删除，幂等；会话、消息、关联的 `atlas_actions` 与 `fact_check_records`（含待确认 action 与待裁决记录）在同一事务内一并清除，删除后列表与详情均不可见，后续 action execute 对该记录返回 404。会话存在进行中的 `/atlas/chat` 时返回 409，待其结束或取消后再删除。前端在二次确认弹窗中确认后调用；调用失败时保留列表项并提示，不得乐观删除。
  - **删除边界**：已通过用户裁决入库的 `sources(USER_DIALOGUE)` 及其 `raw_excerpt` 原文片段、图谱节点/连边不随会话删除回滚（知识资产与 `evidence_links` 溯源链保留）；若需清除已入库内容，需另行走图谱/信源删除流程。

> 领域/知识提案统一经由 `/atlas/chat` 创建候选并返回提案回执，不生成 Action；候选确认在候选中心完成。仅领域补全仍生成 Action，进度与结果通过 `GET /background-jobs/{job_id}` 回看。简报改为事件驱动增量写入、无生成入口；图谱属性可在 Inspector 通过 PATCH 修改。

### 2. 图谱画布与演化管理

- **`GET /api/v1/graph`**（获取某领域图谱子图）
  - **Query 参数**：`domain_id`、`include_inferred=true`、`include_superseded=false`、`status=VERIFIED`、`entity_type`、`relation_type`、`evidence_source_id`。省略 `domain_id` 时取有实体的首个领域；显式不存在的领域返回 404 `DOMAIN_NOT_FOUND`。`entity_type` 过滤节点，端点被过滤掉的边不会返回；`evidence_source_id` 返回该信源直接绑定的实体与关系，以及这些关系的端点实体。
  - **响应 `data`**：`{ "domain_id": "...", "domain_name": "...", "domains": [{ "id", "name", "entity_count" }], "nodes": [...], "edges": [...], "orphan_count": 0, "superseded_edge_count": 0, "legend": {...} }`。`domains` 列出有 `VERIFIED` 实体的领域（每个领域至少有一个根节点），前端视界切换器不再按实体数过滤，直接使用 `/domains` 列表以覆盖历史空领域；节点附带 `degree` 与 `is_root`，根节点可作为画布锚点。事实节点的校准分字段保留在响应中，仅用于系统内部审计，不在画布或详情界面展示。`AI_INFERRED` 节点/边没有证据校准确认分，画布节点标签显示“AI 推断”，详情抽屉只展示 `inference_rationale` 与“不绑定原文证据”的说明；`PENDING_ADMISSION` 候选不出现在图谱中。
  - **已替代边**：默认排除 `superseded_at` 非空的关系，`superseded_edge_count` 仍返回可查看数量；`include_superseded=true` 时返回这些关系，前端淡显点线，详情显示“已替代”审计说明。
- **`GET /api/v1/graph/positions`**（读取领域节点排列）
  - **Query 参数**：`domain_id`（必填；领域不存在返回 404 `DOMAIN_NOT_FOUND`）。
  - **响应 `data`**：`{ "domain_id": "...", "positions": { "ent_...": { "x": 12.5, "y": -34 } }, "updated_at": null }`。坐标为用户手动拖拽后的绝对画布坐标；无保存记录时 `positions={}`、`updated_at=null`。
- **`PUT /api/v1/graph/positions`**（保存领域节点排列）
  - **请求体**：`{ "domain_id": "dom_...", "positions": { "ent_...": { "x": 12.5, "y": -34 } } }`；整表覆盖保存，最多 5000 个节点，坐标须为有限数值（绝对值 ≤ 1,000,000），空对象表示清除排列。
  - **行为**：写入 `graph_layouts` 表（每个领域一行 JSON），不修改实体/关系；重启系统或清理浏览器数据后仍可恢复。
  - **响应 `data`**：`{ "domain_id", "positions", "updated_at" }`。
- **`POST /api/v1/graph/relink`**（画布“重算关系”）
  - **请求体**：`{ "domain_id": "dom_...", "entity_ids": ["ent_..."]? }`；省略 `entity_ids` 时复核整个领域的已验证关系，提供时只复核这些节点一跳内的边。
  - **行为**：创建 `GRAPH_BRIDGE` 后台任务（`mode=RELINK`，`scope=DOMAIN | NEIGHBORHOOD`）；同领域已有 PENDING 邻域任务时合并实体，RUNNING 邻域任务会为新增邻域排队后续任务；全域任务直接返回现有任务。任务先为孤立节点补全关系，再由模型复核所有状态为 `VERIFIED` 的直接边（领域根节点边除外）；AI 推断、原文证据与用户确认的直接边均可被经过现有中间节点的两跳路径替代。原边写 `superseded_by_relation_id` / `superseded_at`，不物理删除。全域单次复核 12 条，`truncated=true` 时通过 `next_offset` 由周度水位扫描继续。
  - **响应 `data`**：`{ "job_id", "status", "job_type": "GRAPH_BRIDGE", "domain_id", "scope", "queued", "entity_count" }`。
  - **图谱读取边界**：`GET /graph` 与实体详情默认排除 `superseded_at` 非空的关系；已替代边可通过 `include_superseded` 查看。
- **`PATCH /api/v1/graph/entities/{entity_id}`**（Inspector 直接编辑节点）
  - **请求体**：`{ name?, entity_type?, aliases?, custom_label?, custom_definition?, expected_updated_at? }`；至少一项。根节点、与路径不一致的 ID 返回 422；`expected_updated_at` 与当前 `updated_at` 不一致返回 409。
  - **行为**：复用图谱编辑的命名/类型/同领域重名/本体校验；若新类型会使现有关系不符合本体则拒绝。写入 `proposed_by=USER_DIRECT`，不新增证据。
  - **响应 `data`**：`{ "target_id", "target_type": "ENTITY", "changes": [{field,label,before,after}], "updated_at" }`。
- **`PATCH /api/v1/graph/relations/{relation_id}`**（Inspector 直接编辑关系）
  - **请求体**：`{ relation_type?, custom_label?, custom_definition?, expected_updated_at? }`；端点不可更换；根关系、已替代关系返回 422；时间戳冲突返回 409。
  - **行为**：复用本体/重复键校验；写入 `proposed_by=USER_DIRECT`，并自动入队两端邻域 `RELINK`。
  - **响应 `data`**：`{ "target_id", "target_type": "RELATION", "changes": [...], "updated_at" }`。
- **`GET /api/v1/graph/search`**（图谱页实体语义搜索与画布定位）
  - **Query 参数**：`q`（必填，1–500 字符）、`domain_id`（可选；提供时限定在该领域并校验存在性，不存在返回 404 `DOMAIN_NOT_FOUND`）、`top_k`（默认 8，1–20）。
  - **检索范围**：仅返回 `status=VERIFIED` 的实体，包含 `is_inferred=1` 的推断实体；与画布默认可见范围一致。检索词同时用于向量召回与名称/别名匹配；未配置向量模型、索引为空、调用失败或超时时 `degraded=true`、`mode=name_fallback`，仅返回名称/别名命中，接口不因向量失败报错。
  - **响应 `data`**：`{ "query", "domain_id", "items": [{ "entity_id", "name", "entity_type", "is_custom", "custom_label", "domain_id", "status", "similarity_score", "match_type": "vector" | "name", "degree", "confidence_score", "is_inferred", "is_orphan" }], "degraded", "mode": "vector" | "name_fallback", "note", "truncated" }`。`match_type` 表示实际命中方式；结果超出工具/接口预算时截断并置 `truncated=true`。检索词会发送给用户配置的向量供应商用于生成查询向量，不发送密钥或本地路径。
- **`GET /api/v1/entities/{entity_id}/detail`**（节点详情与溯源抽屉）
  - **响应 `data`**：`{ "entity": {...}, "domain": {id,name}, "evidence_links": [...], "relations": [...] }`。节点属性含类型、别名、`inference_rationale` 与校准分字段（`self_consistency`、`evidence_grounding`、`ontology_alignment`，校准分仅用于内部审计，前端不展示）；`evidence_links` 含 `evidence_quote` 与原始信源摘要信息；`relations` 含起终点名称与方向所需 ID。每条 `source` 返回真实 `retention_state`（`ACTIVE` / `EXCERPT_PURGED`）与 `saved_by_user`；含证据引用的来源不参与 30 天片段归档，归档片段仍保留 `evidence_quote`，抽屉据此提示原文已归档而不是伪造内容。
- **`GET /api/v1/relations/{relation_id}/detail`**（关系详情与溯源抽屉）
  - **响应 `data`**：`{ "relation": {...}, "source_entity": {id,name,type}, "target_entity": {...}, "domain": {id,name}, "evidence_links": [...] }`；关系不存在返回 404 `RELATION_NOT_FOUND`。   
- **`PATCH /api/v1/sources/{source_id}/favorite`**（溯源抽屉收藏/取消收藏）
  - **请求体**：`{ "saved": true | false }`；更新 `sources.saved_by_user`。收藏后长期保留 `raw_excerpt`；取消收藏后若仍无 `evidence_links` 且未入候选，重新进入 30 天清理窗口。返回 `{ source_id, saved_by_user, retention_state }`；信源不存在返回 404 `SOURCE_NOT_FOUND`（40407）。
  - **清理作业**：由 `RetentionScheduler` 默认每 60 分钟执行一次，无独立 HTTP 触发接口。仅清空 `retention_state='ACTIVE'`、`saved_by_user=false`、`fetched_at` 超过 30 天且无 `evidence_links`、未出现在候选领域、无 `PENDING` / `RUNNING` 或未耗尽自动重试次数（`attempts < 3`）的 `FAILED` 处理行的 `raw_excerpt`；清空后置 `EXCERPT_PURGED` 并写 `excerpt_purged_at`，幂等且不删除 `sources` 索引或证据链。
- **`DELETE /api/v1/sources/{source_id}`**（信源记录显式删除，契约补齐）
  - **行为**：仅在没有 `evidence_links` 引用时允许删除；存在引用返回 409 `SOURCE_HAS_EVIDENCE`（40906），提示先处理关联图谱节点/关系。源不存在返回 404 `SOURCE_NOT_FOUND`（40407）。
  - **级联与清理**：删除 `sources` 行时级联删除 `source_domain_processing`，`fact_check_records.source_id` 置空；同步从 `candidate_domain_pool.supporting_source_ids_json` 移除该来源并重算 `supporting_source_count`。响应 `{ "source_id", "deleted": true, "deleted_processing_count", "candidate_reference_count" }`。
  - **边界**：该接口仅用于用户显式清理无证据引用的信源索引，不作为默认清理手段；删除后同一内容再次抓取会重新入库并重新处理，UI 调用前必须二次确认。当前不向 Atlas 暴露该能力。
- **候选领域 / 领域提案 API**（`/api/v1/evolution/*`）
  - **`GET /api/v1/evolution/overview?status=&origin=`**：返回 `{ items, counts, origin_counts }`。`status` 过滤 `PENDING_CONFIRMATION|PROMOTED|DELETED|ALL`；`origin` 为 `CONVERSATION|SCOUT|ALL`。`items` 含：名称/别名/`normalized_key`、`origins`、`origin_context`、`duplicate_hints`、`origin_domains`、`status`、`judgment_id`、`judgment_status`、`rejudging`、`judgment`、`description`、范围/关键词/核心问题、`admission`、`validation`、`source_need/source_plan/source_plan_status`、领域侦察场景/推荐级别/置信度/理由/逐字证据、支持来源摘要、`promoted_domain_id`、首见/最近/侦察时间。`counts` 按生命周期统计，`origin_counts` 按来源统计。前端候选卡按 `status + judgment_status` 渲染操作；判断中隐藏确认，判断失败显示重新判断。
  - **`GET /api/v1/evolution/candidates/{candidate_id}`**：返回完整候选卡；不存在 404 `CANDIDATE_NOT_FOUND`。
  - **`PATCH /api/v1/evolution/candidates/{candidate_id}`**：编辑候选卡。名称/定义/范围/关键词/核心问题等实质变更会创建新的判断记录并隐藏确认，直到判断完成；别名、信源方案、`required_categories` 等非实质编辑只做确定性校验。`required_categories` 写入 `source_need_json` 并让既有信源方案进入 `STALE`，下一次发现按新类别补齐；`source_plan.items` 可携带 `source_category`。硬错误返回 422，软警告在 `validation.warnings` 返回。已晋升候选拒绝编辑（409）。
  - **`POST /api/v1/evolution/candidates/{candidate_id}/rejudge`**：对失败/待修正/被拒绝候选重新判断；幂等复用活动 `PROPOSAL_JUDGMENT` 任务；返回 `{ candidate_id, job_id, status }`。旧 `/curate` 已删除。
  - **`POST /api/v1/evolution/candidates/{candidate_id}/promote`**：用户确认创建。请求体 `{ "create_active": true|false, "allow_no_sources": false }`；服务端校验 `status=PENDING_CONFIRMATION` 且最新判断为 `ACCEPTED`，然后确定性创建 `seed_domains`、根节点、信源绑定；候选置 `PROMOTED` 并回填 `promoted_domain_id`，`accent_color` 从候选卡复制到种子领域。有有效信源 → `READY`，无有效信源且未显式 `allow_no_sources` → 拒绝；已晋升幂等返回现有领域。
  - **`DELETE /api/v1/evolution/candidates/{candidate_id}`**：硬删除候选行、来源领域、判断记录与活动任务；不保留墓碑。已晋升候选返回 409。
  - **`POST /api/v1/evolution/candidates/{candidate_id}/source-review`**：人工请求信源管理重新生成信源方案；已晋升候选返回 409，存在活动任务时幂等返回；返回 `{ candidate_id, job_id, status, job_type }`。发现任务保留 `origin=USER` 条目、刷新 `origin=WORKFLOW` 条目并排除用户拒绝的 `suggestion_id`。
  - **`GET /api/v1/evolution/candidates/{candidate_id}/source-rejections`**：返回候选级未过期拒绝记录，结构与领域接口相同。候选不存在 404。
  - **`POST /api/v1/evolution/candidates/{candidate_id}/source-rejections/{rejection_id}/restore`** / **`.../re-evaluate`**：候选级恢复与重新评估；语义同领域接口，`re-evaluate` 触发候选 `SOURCE_DISCOVERY` 并返回 `job_id`。恢复不自动把信源加入方案。
  - `supporting_sources` 由 `supporting_source_ids_json` 关联 `sources` 得到，过滤无有效 `channel_id` 的来源（`USER_DIALOGUE`、`WEB_PAGE` 检索结果、已删除渠道）。`evidence_source_id` 是证据记录 `sources.id`，`channel_id` 是首见采集信源 `data_sources.id`；候选卡信源方案与 `domain_sources` 绑定使用 `channel_id`，不是证据 ID。
  - 旧 `POST /api/v1/evolution/promote`、`POST /api/v1/evolution/dismiss` 与 `POST /api/v1/domains` 已在 P6 移除；领域创建、候选忽略只能走候选卡 API。
  - 晋升与忽略均为用户显式操作；系统不自动创建/晋升；候选卡“确认创建”就是人工确认面，不生成 `DOMAIN_CREATE` Action。晋升出的领域被删除时，对应候选记录一并删除。

### 3. 领域、采集渠道、检索工具、简报与系统设置

- **`GET/PATCH/DELETE /api/v1/domains`**
  - **`POST /api/v1/domains` 已在 P6 移除**：领域创建只能由候选领域 `POST /evolution/candidates/{id}/promote` 的确定性 provisioning 服务执行；前端不再提供手动创建表单，Atlas 也不调用创建接口。provisioning 服务直接按候选卡写入 `seed_domains` 并创建根节点/信源绑定。
  - **`PATCH /api/v1/domains/{domain_id}`**：用户直接编辑领域元数据（`is_active` / `name` / `description` / `aliases` / `scope_includes` / `scope_excludes` / `keywords` / `core_questions` / `required_categories`）。名称变更同步领域根节点、旧名保留为别名，并做格式、唯一性与同领域实体重名校验。`required_categories` 取值为 `OFFICIAL | ACADEMIC | CODE | MEDIA | COMMUNITY | STANDARD`，空数组回退默认四类，变更递增 `charter_version`。信源订阅使用 `PUT /domains/{id}/channels`（人工覆盖）；日常发现/绑定/维护由信源管理负责。Atlas 不再发起领域修订或信源订阅 Action。
  - **`GET /api/v1/domains/{domain_id}/source-coverage`**：返回该领域的覆盖矩阵：`level`、`active_source_count`、`core_target`、`core_count`、`required_categories`、`categories: {CATEGORY: {count, active_count, good_count, status: OK|THIN|MISSING}}`、`gaps`、`rejected_count`、`rejected_keys`。缺口只表示该类别没有启用中的信源；偏薄表示有信源但尚无相关产出。领域不存在返回 404。
  - **`GET /api/v1/domains/{domain_id}/source-rejections`**：返回未过期拒绝记录 `items[]`（`rejection_id`、`source_key`、`data_source_id`、`source_name`、`adapter_type`、`origin: USER|WORKFLOW`、`reason`、`created_at`、`expires_at`）。WORKFLOW 记录到期后自动忽略；USER 记录永久保留。领域不存在 404。
  - **`POST /api/v1/domains/{domain_id}/source-rejections/{rejection_id}/restore`**：删除拒绝记录与旧 JSON 键，**不自动绑定信源**；返回 `{ rejection_id, source_key, data_source_id, restored: true, re_evaluated: false }`。
  - **`POST /api/v1/domains/{domain_id}/source-rejections/{rejection_id}/re-evaluate`**：删除拒绝记录并触发一次 `SOURCE_DISCOVERY`；返回相同结构并附 `job_id` / `job_status`。已有活动任务时幂等返回现有任务；拒绝记录不属于该领域时 404。
  - **`POST /api/v1/domains/{domain_id}/name-review`**：只读 AI 名称评审。请求 `{ "name": "新名称" }`；先做格式/唯一性/同领域实体重名等确定性校验，通过后再调用模型评估贴合度、领域重叠、过宽/过窄与营销化风险。返回 `verdict`（`SUITABLE | NEEDS_ADJUSTMENT | UNSUITABLE`）、`changed`、`deterministic {valid, unique, errors, conflicts}`、`assessment {fit, overlap_notes, marketing_risk, suggestions, summary} | null`、`summary`、`degraded`。无可用模型时 `degraded=true`、`assessment=null`，不阻塞保存；不写数据库。
  - `GET` 响应包含：`name` / `aliases` / `description` / `scope_includes` / `scope_excludes` / `keywords` / `core_questions` / `required_categories` / `name_basis` / `creation_source` / `charter_version` / `is_active` / `accent_color` / `onboarding_status`；`channels` 摘要（`id` / `name` / `adapter_type` / `endpoint_or_query` / `source_category` / `authority_tier` / `fetch_interval_sec` / `status` / `bound_by` / `coverage_status` / `last_relevant_at` / `briefing_hit_count`）；`source_coverage`（`level`、有效信源数、核心源目标/实际、类别矩阵、缺口、拒绝摘要）；`entity_count` / `non_root_entity_count` / `relation_count` / `briefing_count`；`profile_job`（仅启动时存量一次性补齐期间存在）；`refresh_job`；`pending_admission_*` 与 `pending_processing_*`。领域创建只走候选领域，不再有公开创建请求体。
  - `POST /api/v1/domains/{domain_id}/profile` 已移除（404/405）：领域画像补齐仅保留启动时存量领域一次性补齐，不提供手动重新生成入口。
  - **`POST /api/v1/domains/{domain_id}/source-review`**：人工请求信源检查；有启用信源时创建 `SOURCE_AUDIT`，否则创建 `SOURCE_DISCOVERY`，返回 `{ job_id, status, job_type }`。信源日常维护由信源管理自动进行，该接口仅用于用户主动触发。
  - **`GET /api/v1/domains/{domain_id}/source-events?limit=`**：返回该领域全部信源的创建/绑定/解绑/暂停/退役/恢复审计事件（含 `source_name`），按时间倒序，最多 200 条。`DomainOut.source_job` 返回最近一次信源发现/审计任务的进度与结果摘要。
  - **`POST /api/v1/domains/{domain_id}/source-events/{event_id}/undo`**：用户撤销最近一条信源管理操作。仅接受 `actor=WORKFLOW` 且 `action∈{BIND,UNBIND,PAUSE,RETIRE}`；绑定类事件只允许该领域+信源的最新 `BIND`/`UNBIND`，状态类事件只允许该信源最新的 `PAUSE`/`RETIRE`/`RESUME`。撤销不删除历史：`BIND→UNBIND`（写 USER 事件并加入拒绝集合）、`UNBIND→BIND`（恢复 USER 绑定并清除拒绝）、`PAUSE/RETIRE→RESUME`（恢复 ACTIVE；退役撤销在无绑定时恢复 USER 订阅）。非最新返回 409 `SOURCE_EVENT_NOT_LATEST`，用户事件/不支持的 action 返回 409 `SOURCE_EVENT_NOT_UNDOABLE`，信源已删除或非 ACTIVE 时拒绝；返回撤销的 action、信源状态与领域 onboarding 状态。
  - **`POST /api/v1/domains/{domain_id}/refresh`**（领域按需采集与分析，人工专属）：为该领域**启用中的订阅信源**确定性创建 `DOMAIN_REFRESH` `background_jobs` 任务并立即返回 `{ job_id, status, progress, result: null, error_message, created_at, finished_at }`。任务依次执行：为每个信源创建 `trigger_source='MANUAL'`、`refresh_domain_id=domain_id` 的 `ingestion_jobs`，绕过订阅基线只向目标领域补建/重置处理行（每信源受条数上限约束）；把该领域 `FAILED` 处理行重新置为 `PENDING`；用后台模型消费一段有界分析预算，走既有相关性过滤、采样抽取与原文证据校验；结果只写 `PENDING_ADMISSION` 候选并回写任务统计，不直接写图谱。同领域已有 PENDING/RUNNING `DOMAIN_REFRESH` 任务时幂等返回现有任务；领域不存在 404 `DOMAIN_NOT_FOUND`；领域停用 409 `DOMAIN_REFRESH_PAUSED`；无启用中的订阅信源 422 `DOMAIN_REFRESH_NO_SOURCES`；无可用后台模型、抓取失败或分析全部失败时 Job 置 `FAILED` 并给出可读原因；运行中可通过既有 `background-jobs` 取消接口停止后续阶段。该接口不向 Atlas 暴露。
  - 停用领域会立即把该领域 `PENDING`/`FAILED` 处理行置为 `SKIPPED`，并取消该领域 PENDING/RUNNING 的 `DOMAIN_REFRESH` 任务与按需采集 `ingestion_jobs`；`run_extraction` 只消费启用领域，重新启用不补跑停用期间积压。已有图谱保留只读。
  - 领域删除会级联清理该领域全部实体（含根节点与待准入/审计行）、关系、指向它们的 `evidence_links`、`briefings`（含 `briefing_entries`）、`domain_sources` 绑定与 `source_domain_processing`，并把该领域 PENDING/RUNNING 的 `background_jobs`、以该领域为目标的活跃按需采集 `ingestion_jobs` 与以该领域为直接目标的待确认 action 置为 `CANCELLED`；共享信源与 `sources` 原始证据保留，Atlas 会话不删除。`DELETE` 返回 `deleted_entity_count` / `deleted_relation_count` / `deleted_evidence_link_count` / `deleted_briefing_count` / `deleted_candidate_count` / `deleted_subscription_count` / `deleted_processing_count` / `cancelled_job_count` / `cancelled_action_count`。有图谱的领域也可直接删除；前端需展示影响面，并对大体量领域要求输入领域名称确认。删除晋升出的领域时同步删除对应候选记录。
- **候选知识 API**
  - **`GET /api/v1/knowledge-candidates?domain_id=&status=`**：全局候选知识列表；`status` 为 `PENDING_CONFIRMATION|INTEGRATION_FAILED|ALL`。返回 `{ domain_id, items, counts: { entities, relations, integration_ready, integration_running, integration_failed } }`。`items` 含 `kind`、`id`、`domain_id/name`、`status`、`trust`、`judgment_id`、`judgment`、实体/关系结构、`evidence_links`、`references`、`inline_issues`、`integration {status, preview, error_message, attempts, generated_at}`。领域路径 `GET /api/v1/domains/{domain_id}/knowledge-candidates` 保留。
  - **`GET/PATCH /api/v1/knowledge-candidates/{item_type}/{item_id}`**：编辑基础字段或 `integration_preview`；实质字段触达 `REINTEGRATING` 并入队，预览编辑做确定性校验并级联清理依赖建议。
  - **`POST /api/v1/knowledge-candidates/{item_type}/{item_id}/integration/retry`**：重试整合；**`/integration/orphan-only`**：把预览标记为仅新增孤岛。
  - **`POST /api/v1/domains/{domain_id}/knowledge-candidates/accept`**：请求 `{ entity_ids, relation_ids, decisions:[{item_type,item_id,mode:INTEGRATE|ORPHAN_ONLY,accepted_proposal_ids}] }`。确认前校验整合状态；READY 时应用所选预览，关系替代仅在显式选择时执行；同组 `co_proposed_entities` 自动确认。前端以实体为确认单位，实体卡内勾选的关系与实体在同一请求中提交；勾选关系整合未 `READY` 时以 `ORPHAN_ONLY` 决策仅写关系边。响应含 `accepted_*`、`co_proposed_entity_ids`、`created_*`、`replacement_relation_ids`、`replaced_relation_ids`、`warnings`、`bridge_job_id`、`relink_job_id`。
  - **`POST /api/v1/domains/{domain_id}/knowledge-candidates/reject`**：硬删除候选、证据、判断、整合行与活动 Job；关系拒绝会级联同组推断端点。
- **`PUT /api/v1/domains/{domain_id}/channels`**（人工覆盖接口）：请求体 `{ "channel_ids": [] }`，校验信源存在且启用，调用时写 `source_binding_events`（actor=USER）。Atlas 不提供此入口；日常信源维护由信源管理负责，创建前由候选卡信源方案覆盖。
- **`GET/POST/PATCH/DELETE /api/v1/data-sources`**（全局采集信源 CRUD；不接收 `domain_id`；接口中的 `channel_id` / `channel_ids` 均指 `data_sources.id`）
  - `GET` 返回每个信源：`id` / `name` / `adapter_type` / `endpoint_or_query` / `adapter_config`（解析后的对象） / `source_category` / `authority_tier` / `topics` / `fetch_interval_sec` / `status` / `created_by`（`USER`/`WORKFLOW`）/ `auto_managed` / `validation_status` / `quality_score` / `last_validated_at` / `retired_at` / `retire_reason` / `last_attempt_at` / `last_fetched_at` / `last_error` / `consecutive_failures` / `consecutive_empty_fetches` / `scheduled` / `schedule_reason` / `bound_domains: [{id, name, is_active, bound_by, auto_managed, coverage_status, last_relevant_at, relevant_item_count, zero_relevance_streak, briefing_hit_count, last_briefing_hit_at}]` / `bound_domain_count` / `active_bound_domain_count` / `briefing_hit_count` / `active_job: {job_id, trigger_source, status, started_at} | null`。
  - `scheduled = status == 'ACTIVE' && (active_bound_domain_count > 0 || source_pool_fetch_all_active)`；`schedule_reason` 为 `SCHEDULED | POOL_ONLY | NO_ACTIVE_DOMAIN | PAUSED`，按 `PAUSED → NO_ACTIVE_DOMAIN/POOL_ONLY → SCHEDULED` 的优先级返回。未绑定任何激活领域或处于暂停状态的信源 `scheduled=false`；P1 全库兜底池开启后，未绑定信源返回 `POOL_ONLY`。
  - `POST` 请求体：`name`、`adapter_type`、`endpoint_or_query`、`adapter_config`（按类型校验）、`source_category`（可选，缺省由确定性分类器推断）、`authority_tier`（可选，缺省按类别推断：OFFICIAL/ACADEMIC/STANDARD → PRIMARY）、`topics`（可选字符串数组）、`fetch_interval_sec`（默认 21600，最小 60）、`status`（默认 `ACTIVE`）。`adapter_type` 接受 `ARXIV`/`SEMANTIC_SCHOLAR`/`RSS_ATOM`/`GITHUB_TOPIC`/`WEB_MONITOR`；未知类型返回 422 `ADAPTER_NOT_AVAILABLE`；`adapter_type` 创建后不可修改；同一 `(adapter_type, endpoint_or_query)` 返回 409 `DUPLICATE_CHANNEL`；返回创建后的信源对象（与 GET 列表项同构）。
  - `PATCH /api/v1/data-sources/{id}` 支持名称、端点、`source_category`、`authority_tier`、`topics`、`fetch_interval_sec`、启停状态（`ACTIVE`/`PAUSED`）与适配器配置；**采集频率只在数据信源接口设置（POST/PATCH），领域接口不接收频率**；`adapter_type` 不可修改；端点重复返回 409 `DUPLICATE_CHANNEL`；返回更新后的信源对象。修改类别但未显式给权威级别时，权威级别按新类别重算。端点或适配器配置变更时清空 `last_attempt_at`、`last_error`、`consecutive_failures` 与 `consecutive_empty_fetches`，下一次调度时执行抓取；保留的 `last_fetched_at` 表示旧配置下的最近成功，UI 需标注。存在 `PENDING`/`RUNNING` 任务时，修改端点、适配器配置或抓取频率返回 409 `SOURCE_BUSY`；名称与启停状态可随时修改，`PAUSED` 在当前任务结束后生效。
  - **人工/自动控制面**：公开 `/data-sources` 接口代表人工控制面，`POST` 创建记 `created_by=USER`、`auto_managed=false`；信源管理通过内部服务创建/绑定，记 `created_by=WORKFLOW`、`auto_managed=true`，并写 `source_binding_events`。用户 `PATCH` 自动创建的信源时，将其 `auto_managed` 置 0，避免信源管理后续覆盖用户配置。信源管理不调用公开 `DELETE`；全局删除仍由人工确认。
  - **审计查询**：`GET /api/v1/data-sources/{id}/binding-events?domain_id=&limit=` 返回该信源/领域的创建/绑定/解绑/暂停/退役/恢复事件（`actor`/`reason`/`created_at`/`source_name`），供设置页与领域详情展示。领域级聚合见 `GET /domains/{domain_id}/source-events`；信源管理事件可通过领域级 `undo` 接口撤销。
  - `DELETE /api/v1/data-sources/{id}` 为硬删除：存在 `PENDING`/`RUNNING` 任务时返回 409 `SOURCE_BUSY`；否则级联删除 `domain_sources` 订阅与 `ingestion_jobs` 历史，历史 `sources.channel_id` 置空但保留 `sources`/`evidence_links`/`source_domain_processing`；返回 `{ "deleted_subscription_count": n }`。
  - `GET /api/v1/data-sources/jobs/{job_id}`：返回 `{ job_id, data_source_id, refresh_domain_id, trigger_source, status, raw_item_count, new_source_count, dispatched_count, error_message, created_at, started_at, finished_at }`；不存在返回 404 `JOB_NOT_FOUND`。
  - 手动触发抓取不提供独立的信源级入口：本地按需采集统一通过 `POST /api/v1/domains/{domain_id}/refresh` 由领域卡片触发，以便 `refresh_domain_id` 限定分发目标并绕过该领域的订阅基线；全局信源仍按自身频率接受定时调度。该入口不向 Atlas 暴露工具。
  - 本版不单独建长期抓取日志表，`last_*`、`consecutive_failures`、`consecutive_empty_fetches`、`active_job` 与 `ingestion_jobs` 即抓取状态；长期历史日志留待后续扩展。
- **`GET/PATCH /api/v1/configs`**（读写 `system_configs` 中需要在治理参数页暴露的领域侦察上限与信源管理阈值/配额；**不包含 DF/独立信源数晋升阈值**；启动默认模型统一通过 providers 接口管理，避免与治理参数混用；其余抽取/模型配置为系统内部默认值，不在此接口暴露）。
  - 请求与响应 `data` 同构：`{ "scout": { "max_candidates_per_item": 3 }, "source": { "zero_relevance_unbind_threshold": 20, "no_relevant_days": 90, "max_sources_per_domain": 15, "max_sources_per_category": 3, "cold_start_days": 45, "news_scan_include_patch": false, "max_new_sources_per_day": 10, "max_audits_per_day": 12, "audit_interval_hours": 24, "discovery_search_api_enabled": false } }`；`max_candidates_per_item` 必须为 1–10 整数；信源阈值需在服务端做范围校验；PATCH 可只提交 `scout` 或 `source` 之一，响应始终返回完整结构；PATCH 中新字段可省略，省略时保留原值；超出范围或携带未暴露字段返回 422。最低探测质量分 `source.min_quality_score` 由后端内部维护（默认 0.6），不出现在 GET/PATCH 的用户配置结构中。首次启动自动写入默认值，历史非法值在启动时修复为默认值。`max_sources_per_domain` 表示每领域核心信源上限；`max_sources_per_category` 限制每个类别核心源数；`cold_start_days` 为冷启动保护天数（0 关闭）；`news_scan_include_patch` 控制“最新扫描资讯”是否展示纯 PATCH 版本。`max_audits_per_day=0` 关闭周期审计，但手动 source-review 仍可用；搜索 API 开关默认关闭。   
- **`GET/POST/PATCH/DELETE /api/v1/search-tools`**（检索与核验工具配置：Tavily / SearXNG 的端点、加密 API Key、连接测试与启停；与 `data_sources` 分离，供 `web_search` 与工作流 1 共用）
  - `GET` 返回 `{ items: [{ id, name, provider_type, provider_name, endpoint, requires_key, has_key, api_key_hint, status, is_enabled, last_test_at, last_latency_ms, last_error, created_at, updated_at }], providers: [{ provider_type, name, default_endpoint, requires_key, apply_url, apply_text, description, endpoint_placeholder }] }`；仅返回脱敏提示，永不含明文 Key。
  - `POST` 请求体 `{ provider_type: "TAVILY" | "SEARXNG", name?, endpoint?, api_key? }`；端点规范化为 http(s) 基础 URL（去掉尾部 `/search`），同一 `(provider_type, endpoint)` 返回 409。带 Key 的配置必须通过连接测试才落库，测试失败返回 502 且不写入；SearXNG 无 Key 时允许先保存失败状态供稍后测试。成功返回最新列表快照。
  - `PATCH /{tool_id}` 支持 `name` / `endpoint` / `api_key` / `status`（仅 `UNTESTED` / `DISABLED`）；提交新 Key 同样先测试后加密保存；端点变化将状态置回 `UNTESTED`，`DISABLED` 工具即使测试成功也保持停用。`status` 不可直接设为 `CONNECTED`。
  - `DELETE /{tool_id}` 硬删除工具与密文；返回最新列表快照。
  - `POST /{tool_id}/test` 使用已保存密钥执行一次最小检索（Tavily / SearXNG 的 `/search`），返回 `{ result: { ok, latency_ms, message }, snapshot }`；成功置 `CONNECTED`，失败置 `ERROR`（停用工具保持 `DISABLED`），错误摘要脱敏。
  - `web_search` 与工作流 1 只选择最新 `CONNECTED` 工具；工具停用、待测试或连接失败时不会参与检索，按普通 `degraded=True` 工具结果返回。   
- **`GET /api/v1/providers`** & **`PATCH /api/v1/providers/{provider_id}`**（供应商目录、端点与模型配置）
  - `GET` 返回供应商静态元数据、脱敏密钥状态、端点、连接状态（`已连接` / `待复测` / `连接失败` / `未设置` / `无需密钥`）、模型列表（含 `model_kind` 用途标记与 `is_selected` 勾选标记）、有效启动默认模型与 `available_models`（供设置页和Atlas共用的已连接勾选模型列表）。`model_kind` 取值为 `CHAT`（语言/对话）或 `EMBEDDING`（向量）；`available_models` 只包含 `CHAT` 模型。
  - `PATCH` 支持端点自动保存、模型启用状态与勾选状态、内置/自定义模型增删；模型采用显式增量项 `{ model_id, display_name?, model_kind?, enabled?, is_selected?, deleted? }`，未出现的模型保持不变，`deleted: true` 对内置/自定义模型均生效并以软删除持久化，重启后不会被种子数据恢复；新增同 ID 模型会复活原软删除行并保持未勾选。新增模型未显式给出 `model_kind` 时按模型 ID 命名约定判定（如 `text-embedding-*`、`embedding-*`、`bge-*`、`nomic-*`、`mxbai-*`、`gte-*`、`e5-*` 判为向量）。服务端校验勾选模型必须启用、未删除且为 `CHAT`；向量模型禁止勾选到输入框模型选择器。新增模型名称原样保存，不追加厂商后缀。
- **`PUT /api/v1/providers/{provider_id}/key`**：测试并保存 API Key；测试失败不落库。成功时返回 `{ result, snapshot }`，`result` 与测试接口同构（含模型名审计结果），前端据此在保存成功后立即提示模型名问题。
- **`DELETE /api/v1/providers/{provider_id}/key`**：移除密钥并将供应商置为未连接。
- **`POST /api/v1/providers/{provider_id}/test`**：对已保存密钥或临时提交的密钥执行连接测试。临时密钥仅返回测试结果，不落库、不改连接状态；已保存密钥（或无需密钥的 Ollama）复测会更新连接状态、延迟与 `last_test_*`。保存后的“测试”按钮复用此接口。响应 `result` 额外包含 `model_audit`：`{ performed: bool, remote_models: string[], model_kinds: { [model_id]: "CHAT" | "EMBEDDING" }, issues: [{model_id, suggestion}] }`，用于展示服务端模型列表、模型用途与不可用模型名建议。
- **`GET /api/v1/providers/{provider_id}/remote-models`**：使用已保存密钥（Ollama 无需密钥）发起零 token 的元数据请求，返回供应商当前在服务中的模型列表 `{ provider_id, models: string[], model_kinds: { [model_id]: "CHAT" | "EMBEDDING" } }`。OpenAI 兼容端点读取 `GET {endpoint}/models`，Ollama 读取 `GET {endpoint}/api/tags`；端点不支持列表接口时返回 422 并提示手动输入。该接口只读，不改连接状态，供“获取可用模型”面板一键导入并展示“向量”标识。
- **`PUT /api/v1/providers/startup-default`**：设置全局启动默认模型，请求体 `{ "provider_id": "deepseek", "model_id": "deepseek-chat" }`，后端校验对应供应商已连接，且该模型已勾选、启用、未删除。   
- **`GET/PUT/DELETE /api/v1/embedding`**（向量检索模型与索引状态）：
  - `GET` 返回当前选择、向量维度、已索引/总实体数、待索引数、最近完成时间与最近错误；未配置时 `configured=false`，其余字段为空。
  - `PUT` 请求体 `{ provider_id, model_id }`；供应商必须已连接，模型必须已启用、未删除且 `model_kind=EMBEDDING`，但不要求 `is_selected`。保存后清空最近错误并唤醒后台索引器；模型切换后旧向量保留但不会被读取，索引器按新模型重建。
  - `DELETE` 清空配置、索引状态、全部 `entity_embeddings` 与候选领域向量缓存，返回未配置状态。三个接口均不含密钥或供应商端点。 
> 简报 API 本组已落地；旧 `POST /briefings/generate` 不再保留。

- **`GET /api/v1/briefings`**（简报列表）：`domain_id` 可选、`limit` 默认 20 / 最大 100；返回 `{ "briefings": [{ "briefing_id", "domain_id", "domain_name", "briefing_date", "period_start", "period_end", "status", "title", "digest", "entry_count", "tech_entry_count", "system_entry_count", "created_at", "updated_at", "digest_updated_at", "closed_at" }] }`。`digest` 为最多 5 条 `{entry_id, text, domain_id, evidence_count}`，只包含 `NEWS` / `VERIFIED_FACT` / `CANDIDATE`；列表只返回含科技类条目的期号，不返回完整正文或条目流。显式传入不存在的 `domain_id` 返回 404 `DOMAIN_NOT_FOUND`。
- **`GET /api/v1/briefings/current?domain_id=...`**（当前直播刊，`domain_id` 必填）：返回 `{ "day": "2026-12-09", "timezone": "Asia/Shanghai", "briefing": { ...同详情... } | null }`；该领域当前本地日无含科技类条目的期号时 `briefing=null`，用于简报页判断当前领域当日是否存在可读期号。
- **`GET /api/v1/briefings/latest?domain_id=...`**（Atlas 与简报页读取最近一期，`domain_id` 必填）：返回 `{ "briefing": { ...同详情... } | null }`；返回包含当日 `LIVE` 期号在内的最近一期科技类简报，无符合条件的期号时 `briefing=null`。Atlas 只读取 `digest` 与板块摘要，不读取完整条目流。
- **`GET /api/v1/briefings/{briefing_id}?after_seq=0&limit=50`**（简报详情）：返回期号元数据、`digest`、扁平板块字段、首屏 `entries`、`next_seq`、`has_more`、`citation_index`、`meta` 与 `generated_by_model`。板块固定为 `news_scan`（最新扫描资讯，`UNVERIFIED`）、`core_progress`（仅 `VERIFIED`）、`cross_domain` 与可选 `optional_commentary`；板块只由 `ACTIVE` 的科技类条目派生，`items` 复用 `{text, citation}` 形状，空板块的 `summary` 为空字符串、`items` 为空数组，不返回占位文案。条目返回 `event_key` / `resonance_count` / `resonance_level`，以及 `accent_color` / `subject_domain_name`（`CANDIDATE` 条目取候选领域颜色与名称，其余取种子领域）；`news_scan` 默认过滤 `payload.release_level=PATCH` 的 GitHub Release，但条目接口仍保留完整记录，可用 `source.news_scan_include_patch` 关闭过滤。`entries` 只返回 `NEWS` / `VERIFIED_FACT` / `CANDIDATE`，默认按 `seq DESC`，包含 `ACTIVE` / `SUPERSEDED` / `DISMISSED` 并返回 `status`；`after_seq` 为增量游标，`limit` 默认 50 / 最大 200。`citation_index` 的 URL 仅来自本地 `sources` 且必须为 http(s)。期号不存在返回 404 `BRIEFING_NOT_FOUND`；`after_seq` 非法返回 422 `BRIEFING_CURSOR_INVALID`。条目正文不可编辑，不提供更新接口。
- **`GET /api/v1/briefings/{briefing_id}/entries?after_seq=50&limit=50&kind=NEWS`**（条目增量）：返回 `{ "entries": [...], "next_seq": 51, "has_more": false, "briefing": { "status", "updated_at", "digest_updated_at", "period_end", "counts" } }`；`kind` 可选，仅限 `NEWS` / `VERIFIED_FACT` / `CANDIDATE`；每次返回期号状态，便于判断是否已收盘。`limit` 默认 50 / 最大 200；`after_seq` 非法返回 422 `BRIEFING_CURSOR_INVALID`；`kind` 非法返回 422；期号不存在返回 404 `BRIEFING_NOT_FOUND`。
- **`DELETE /api/v1/briefings/{briefing_id}`**（整期删除）：硬删除该期及其全部 `briefing_entries`，返回 `{ "briefing_id", "domain_id", "briefing_date", "deleted": true }`；不存在返回 404 `BRIEFING_NOT_FOUND`。删除不可恢复；删除 `LIVE` 后同日后续条目会以新期号重新开刊，删除 `CLOSED` 后同日不会自动重建。
- **已移除：`POST /api/v1/briefings/generate`**：不再支持手动生成；简报由事件驱动增量写入。相关 `BRIEFING_JOB_BUSY` / `BRIEFING_ALREADY_EXISTS` 409 语义与生成进度条一并移除；历史 `BRIEFING_GENERATION` Job 仍可通过 `GET /background-jobs/{job_id}` 读取。

## 四、 推荐的后端目录骨架（对齐 v0.1 MVP）

把这几层落成清晰目录，编码助手 就能按模块写单测和接接口：

Plaintext

```
backend/
├── app/
│   ├── main.py                  # FastAPI 入口、CORS、生命周期调度器
│   ├── api/v1/                  # 路由层：atlas chat/actions/sessions, graph, evolution, domains, data-sources, search-tools, embedding, configs, providers, background-jobs, briefings
│   ├── schemas/                 # Pydantic 契约：枚举、能力输入输出、工作流输入输出、API DTO
│   ├── db/                      # SQLite 连接管理(WAL+短事务，严禁事务内调LLM)、建表初始化、Repository 层
│   ├── providers/               # LLM / Embedding 供应商客户端(含 Tool Calling/SSE)与路由封装
│   ├── capabilities/            # CapabilityRegistry、ToolRegistry、内置能力（web_search/propose_domain/propose_knowledge/propose_domain_enrichment/execute_graph_edit/domain_scout/fetch_due_sources/run_extraction）
│   ├── workflows/               # AtlasRunner、领域侦察/领域判断/知识判断/候选知识整合/信源管理/简报生成、System Prompt；确定性工作流
│   └── services/                # Atlas 会话/action 执行、候选领域/provisioning、信源管理/审计、配置治理、调度器、抓取任务、分域处理账本、后台长任务与简报
└── tests/                       # Pytest：证据校验、候选知识、孤岛推理补全、API 集成测试
```

到这里，**架构分层、数据库 Schema、7 大执行单元工作流与 Prompt 契约、以及 Provider/Tool/API 工程细节**都已经齐了。你接下来打算直接让 编码助手 先搭哪一块（比如 **SQLite 建表 + Provider/Tool 层 + 置信度计算单测**）？