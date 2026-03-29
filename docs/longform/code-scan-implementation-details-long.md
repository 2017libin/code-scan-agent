# 代码扫描项目实现细节文档

> 这是 `docs/longform/` 下的长文参考文件，仅供人类补查细节，不供 agent 直接整篇读取。agent 必须先从入口页开始，只能按需局部查阅本文件。

本文是对 [code-scan-project-overview.md](./code-scan-project-overview.md) 的进一步展开，目标不是重复项目骨架，而是把它补成一份更接近“可以直接开工”的实现说明。重点覆盖模块边界、数据模型、`tools` 定义、脚本执行契约、产物格式和最小可用版本的落地顺序。

## 1. 文件定位

这份文档讨论的重点，不是“代码扫描系统理论上可以多聪明”，而是“第一版应该怎样用可控的工程方式跑起来”。它主要回答四类问题：

- 哪些步骤必须由 Python 控制面直接推进
- 哪些环节适合交给 Agent 做局部语义判断
- 层与层之间通过什么结构化对象和产物文件交接
- 第一版为了可恢复、可复盘、可扩展，需要先把哪些边界写死

因此，本文默认站在 `v1` 落地视角做取舍：

- 优先选择 artifact-first、可恢复、可调试的实现
- 优先选择固定 `tools` profile，而不是高度动态的 agent runtime
- 优先选择单机、单工作区、单次扫描闭环，不展开分布式调度
- 不讨论生产级沙箱、多租户隔离和超大规模集群编排

## 2. 核心技术原理概括

### 2.1 Python 负责控制面，Agent 负责局部语义判断

这个系统最关键的取舍，不是“尽量多用 Agent”，而是“把 Agent 放到最需要语义判断的位置”。因此：

- 接口发现、任务生成、事实提取、聚合去重、文件落盘优先由 Python 完成
- 漏洞判断、脚本修正、证据解释、最终裁决交给 Agent
- 主流程由 `LeadOrchestrator` 作为显式状态机推进，而不是包装成一个通用 Lead Agent

这样做的核心收益是控制面稳定，判断面灵活。

### 2.2 发现链路必须形成闭环

这里的 discovery 不是“一次性跑个脚本把接口导出来”就结束，而是一个闭环：

`ArchitectureProfile -> ScriptMatch -> interfaces.json -> ValidationReport -> repair_or_generate`

这意味着接口发现能力不是黑盒，而是一个可验证、可回退、可修补的工程链路。只有把校验环节纳入主流程，后面的 checker、scanner 和 verifier 才有可靠入口。

### 2.3 证据目录和证据正文要分离

本文里反复强调 `available_evidence` 和 `read_evidence_span(evidence_id)` 的区别，背后其实是一个上下文治理原则：

- `available_evidence` 只给证据目录，告诉 Agent “有哪些证据可以看”
- `read_evidence_span()` 才按 ID 返回正文，告诉 Agent “这段原始证据到底是什么”

这样既保留了代码可复读性，又避免在任务上下文里一次性塞入大量源码。

### 2.4 固定 tool profile 优于动态拼装 action space

第一版不追求“每个提示词都临时组一套工具”，而是把可见能力稳定收敛成三组 profile：

- Script Planner tools
- Scanner Agent tools
- Verifier Agent tools

固定 profile 的价值，不只是 prompt 更好写，更重要的是权限边界、调试方式和失败行为都更稳定。

### 2.5 任务级隔离优于全局长对话

扫描系统天然适合“一个接口任务 + 一个 scanner = 一个局部上下文”。原因是：

- 各接口之间大多彼此独立
- 不同 scanner 的判断路径和关注点不同
- 全局共享长对话容易把无关任务的噪声带进来

所以这里更像“批量运行许多小型隔离 agent”，而不是维护一个持续膨胀的总对话。

### 2.6 artifact-first 才能恢复、复现和复盘

从 `architecture_profile.json` 到 `findings.final.jsonl`，本文几乎把每个阶段都要求落盘。这样设计不是为了“文件多”，而是为了三件事：

- 失败时可以只重跑局部阶段
- 复盘时可以沿着产物链回看每一步输入输出
- 后续替换 scanner、checker 或模型时，不必冲击整个主流程

## 3. 整体架构

可以把这套系统理解成“一个 Python 状态机，包住两个局部 Agent 执行器和一条证据链”：

```mermaid
flowchart TD
    A["CLI / ScanRequest"] --> B["LeadOrchestrator"]
    B --> C["ScannerRegistryLoader"]
    B --> D["ArchitectureAnalyzer"]
    D --> D1["architecture_profile.json"]
    B --> E["DiscoveryService"]
    E --> E1["script_match.json"]
    E --> E2["interfaces.json"]
    B --> F["DiscoveryValidator"]
    F --> F1["validation_report.json"]
    F1 -->|"needs_regeneration"| E
    B --> G["TaskBuilder"]
    G --> G1["tasks.json"]
    B --> H["CheckerRunner"]
    H --> H1["task_facts.jsonl"]
    B --> I["ScannerExecutor"]
    I --> I1["findings.raw.jsonl"]
    B --> J["FindingAggregator"]
    J --> J1["findings.candidates.json"]
    B --> K["VerifierExecutor"]
    K --> K1["findings.final.jsonl"]
    K --> K2["summary.json"]
```

这里需要特别强调一点：系统中心不是一个持续 tool loop 的 Lead Agent，而是 `LeadOrchestrator` 这个显式编排器。Agent 只在局部场景里承担“脚本修补”“单任务漏洞判断”“候选结果裁决”这类高语义密度工作。

## 4. 执行流程总览

如果把整套实现压缩成一条主线，可以概括为下面 13 步：

1. 接收 `ScanRequest`，创建 `scan_id` 和运行目录。
2. 加载扫描器注册表，校验请求的类别是否合法。
3. 分析目标仓库架构，生成 `ArchitectureProfile`。
4. 匹配可复用 discovery 脚本，必要时生成或修补脚本。
5. 运行 discovery，产出 `interfaces.json`。
6. 抽样校验接口结果和源码是否一致，必要时回到 discovery 修补。
7. 基于接口生成 `tasks.json`，并交给 `TaskManager` 初始化任务快照。
8. `TaskManager` 顺序遍历 `tasks`，每开始一个任务就立即写入 `running`。
9. 由 checker 围绕单接口提取事实和 `evidence_refs`，写入 `task_facts.jsonl`，再立即更新为 `facts_ready`。
10. 根据当前任务使用的一个或多个 scanner 或 subagent 依次扫描，得到 `findings.raw.jsonl`。
11. 当前任务全部 scanner 完成后，由 `TaskManager` 立即更新该任务为 `completed`。
12. 聚合候选发现，再交给 verifier 做最终裁决。
13. 写入 `findings.final.jsonl` 和 `summary.json`，为 `resume`、复盘和对外消费提供入口。

这条主线有两个回环点：

- discovery 结果不可信时，回到脚本修补或重生成
- 任务执行中断时，依赖 `tasks.json`、`task_facts.jsonl`、`findings.raw.jsonl` 做阶段恢复

## 5. 设计落地原则

为了让这个代码扫描系统既能运行，又能逐步演进，第一版实现建议坚持下面五条原则：

- Python 优先处理机械工作。接口发现、任务生成、事实提取、聚合去重、文件落盘都优先交给 Python 代码。
- Agent 优先处理语义判断。漏洞扫描、脚本修正、证据解释、最终裁决由 Agent 负责。
- 一切通过结构化对象交接。层与层之间只传递 `InterfaceRecord`、`ScanTask`、`TaskFacts`、`RawFinding`、`VerifiedFinding` 这类稳定对象。
- `tools` 集合尽量固定。不要在一次扫描中频繁更换工具集合，优先通过参数和权限控制行为，而不是动态改 action space。
- 先把可观测性做出来。每次 agent attempt 都要保留 LLM 输出、tool 调用、耗时和 token 统计，方便后续评估误报来源、prompt 退化和工具设计问题。

这五条原则的直接收益是：

- 更容易调试，因为每一步都有输入输出文件。
- 更容易复现，因为中间产物都能落盘。
- 更容易扩展，因为新增扫描器或替换模型时不会冲击主流程。
- 更容易控成本，因为 Agent 只消费裁剪后的上下文，而不是全仓库源码。
- 更容易优化，因为可以从 transcript、调用统计和失败模式里反推模型、prompt 和工具边界该怎么调。

## 6. 模块如何映射为代码

基于概览文档中的目录结构，建议把关键调用链落实为下面几层：

```text
cli.py
  -> app.py
  -> orchestrator/lead.py
  -> orchestrator/task_manager.py
  -> registry/loader.py
  -> architecture/analyzer.py
  -> discovery/reuse.py
  -> discovery/runner.py
  -> discovery/validator.py
  -> planning/task_builder.py
  -> checkers/*
  -> agents/scanner_executor.py
  -> aggregation/*
  -> agents/verifier_executor.py
  -> storage/*
```

也可以先把这些模块按“入口、控制面、发现链路、判断链路、运行时”粗分成下面几层：

| 层 | 代表模块 | 主要责任 |
|---|---|---|
| 入口与装配层 | `cli.py`、`app.py`、`config.py` | 接收请求、装配依赖、固定运行参数 |
| 控制面编排层 | `orchestrator/lead.py`、`orchestrator/task_manager.py` | 推进状态机、处理恢复、协调各阶段输入输出，并在每个任务完成后立即更新任务状态 |
| 发现与规划层 | `architecture/*`、`discovery/*`、`planning/*` | 识别架构、发现接口、校验结果、生成任务 |
| 事实提取与判断层 | `checkers/*`、`agents/*`、`aggregation/*` | 围绕单接口提取证据、运行 scanner/verifier、聚合裁决 |
| 运行时与存储层 | `runtime/*`、`storage/*` | 提供命令执行、工作区约束、重试和 artifact 落盘能力 |

对应实现职责如下。

### 6.1 `cli.py`

`cli.py` 只负责命令入口和参数解析，不承担业务逻辑。建议保留三个子命令：

- `scan`
- `resume`
- `verify`

建议参数定义如下：

```python
@dataclass
class ScanArgs:
    project_root: str
    categories: list[str]
    include_paths: list[str] | None = None
    exclude_paths: list[str] | None = None
    max_concurrency: int | None = None
    scan_id: str | None = None
```

`scan` 负责完整流程，`resume` 负责从 `tasks.json` 中恢复未完成任务，`verify` 只重跑聚合与验证阶段。

### 6.2 `app.py`

`app.py` 是应用装配层，负责初始化依赖，不负责扫描逻辑本身。建议它创建并注入以下对象：

- `Settings`
- `ScannerRegistryLoader`
- `ArtifactStore`
- `CommandRunner`
- `ArchitectureAnalyzer`
- `DiscoveryValidator`
- `LeadOrchestrator`
- `TaskManager`
- `LlmClient`

推荐实现方式：

```python
class App:
    def __init__(self, settings: Settings):
        self.settings = settings
        self.command_runner = CommandRunner(settings.runtime)
        self.artifact_store = ArtifactStore()
        self.registry_loader = ScannerRegistryLoader()
        self.llm_client = LlmClient(settings.llm)
        self.architecture_analyzer = ArchitectureAnalyzer()
        self.discovery_validator = DiscoveryValidator()
        self.task_manager = TaskManager(artifact_store=self.artifact_store)
        self.orchestrator = LeadOrchestrator(
            settings=settings,
            runner=self.command_runner,
            artifact_store=self.artifact_store,
            registry_loader=self.registry_loader,
            llm_client=self.llm_client,
            architecture_analyzer=self.architecture_analyzer,
            discovery_validator=self.discovery_validator,
            task_manager=self.task_manager,
        )
```

这样 CLI、HTTP API、CI Job 都可以复用同一个装配入口。

### 6.3 `config.py`

建议 `config.py` 负责解析 `configs/settings.yaml`，并输出强类型配置对象。这里建议遵循“约定大于配置”，不要把目录路径和 discovery 策略做成可选开关。第一版配置只保留真正需要调整的运行参数：

```yaml
llm:
  provider: openai
  model: gpt-5-mini
  verifier_model: gpt-5
  temperature: 0.1

runtime:
  max_concurrency: 3
  command_timeout_seconds: 120
  llm_timeout_seconds: 180
  max_retries: 2

scan:
  default_categories:
    - authorization
```

路径约定建议固定为：

- 扫描运行产物默认写入 `artifacts/runs/<scan_id>/`
- Agent 生成的临时脚本默认写入 `artifacts/generated/`
- 稳定沉淀的脚本默认放在 `scripts/`

也就是说，接口发现阶段始终按“Python-first”执行：

1. 先分析当前项目架构，输出结构化 `ArchitectureProfile`
2. 再搜索约定路径下是否已有适配该架构的可复用 Python 脚本
3. 如果没有，再生成 Python 脚本补齐
4. 运行脚本提取接口，并抽样校验接口和实际源码是否一致
5. 生成脚本先写入 `artifacts/generated/`，验证稳定后再沉淀到 `scripts/`

### 6.4 `orchestrator/lead.py`

`LeadOrchestrator` 是唯一拥有全局视角的协调器。它不直接做底层扫描，而是编排整个状态机。建议公开以下核心方法：

```python
class LeadOrchestrator:
    def run_scan(self, request: ScanRequest) -> ScanResult: ...
    def resume_scan(self, scan_id: str) -> ScanResult: ...
    def rerun_verification(self, scan_id: str) -> ScanResult: ...
```

`run_scan()` 内部建议严格按固定步骤执行：

1. 创建 `scan_id`
2. 加载扫描器注册表
3. 校验用户要求的类别
4. 分析目标仓库架构
5. 匹配、生成或修补接口发现脚本
6. 运行接口发现脚本
7. 抽样验证接口结果和源码是否一致
8. 生成 `tasks.json`，并初始化 `TaskManager`
9. `TaskManager` 按顺序遍历 `tasks`，先把当前任务标记为 `running`
10. 针对当前任务运行检查器，产出事实后由 `TaskManager` 立即更新为 `facts_ready`
11. 针对当前任务使用的一个或多个 scanner 依次运行扫描 Agent
12. 当前任务所有 scanner 完成后，由 `TaskManager` 立即更新该任务为 `completed`
13. 聚合原始发现
14. 运行验证 Agent
15. 写入最终产物和摘要

这里可以把“`run_subagent`”理解为第 9 到第 12 步的任务内循环：先遍历 `tasks`，再根据 `resolve_scanners(task, registry)` 得到该任务使用的 scanner 或 subagent 列表，并按顺序逐个执行。

### 6.5 `orchestrator/task_manager.py`

`TaskManager` 只负责“任务级状态推进与落盘”，不负责做扫描判断本身。这样 `LeadOrchestrator` 关注阶段编排，`TaskManager` 关注单任务生命周期，职责会更清楚。

建议它至少承担下面几件事：

- 初始化 `tasks.json` 的任务快照
- 提供按顺序遍历待执行任务的入口
- 在 `task_started`、`facts_ready`、`task_completed`、`task_failed` 时同步更新 `tasks.json`
- 在每次状态变化时追加 `events.jsonl`
- 为 `resume` 提供“哪些任务还没真正完成”的筛选结果

推荐接口可以先保持很小：

```python
class TaskManager:
    def initialize(self, scan_dir: Path, tasks: list[ScanTask]) -> None: ...
    def iter_runnable_tasks(self) -> Iterable[ScanTask]: ...
    def start_task(self, task_id: str, scanner_ids: list[str]) -> None: ...
    def mark_facts_ready(self, task_id: str) -> None: ...
    def mark_scanner_finished(self, task_id: str, scanner_id: str) -> None: ...
    def mark_task_completed(self, task_id: str) -> None: ...
    def mark_task_failed(self, task_id: str, error: Exception) -> None: ...
```

其中最重要的约束是：每完成一个任务，都必须由 `TaskManager` 立即把内存中的任务状态刷回 `tasks.json`，而不是等整批扫描结束后再统一回写。这样 `resume` 才能可靠地从最近一个已完成任务继续。

## 7. 核心数据模型

第一版推荐直接使用 `pydantic` 或 `dataclasses`。如果后续要接 API、Web 或 JSON Schema，`pydantic` 会更省事。

### 7.1 关键对象

```python
from pydantic import BaseModel, Field


class InterfaceRecord(BaseModel):
    interface_id: str
    name: str | None = None
    method: str
    path: str
    module: str | None = None
    file_path: str
    line: int
    framework: str | None = None
    handler: str | None = None
    auth_hint: str | None = None
    input_schema_hint: str | None = None


class TaskTarget(BaseModel):
    method: str
    path: str
    file_path: str
    line: int


class CodeSpan(BaseModel):
    file_path: str
    start_line: int
    end_line: int


class EvidenceRef(BaseModel):
    evidence_id: str
    kind: str
    span: CodeSpan
    source: str
    reason: str
    content_hash: str | None = None


class ScanTask(BaseModel):
    task_id: str
    interface_id: str
    requested_categories: list[str]
    target: TaskTarget
    status: str = "pending"
    scanner_ids: list[str] = Field(default_factory=list)
    completed_scanners: list[str] = Field(default_factory=list)
    retry_count: int = 0
    last_error: str | None = None
    started_at: str | None = None
    updated_at: str | None = None
    completed_at: str | None = None


class TaskFacts(BaseModel):
    task_id: str
    interface_id: str
    checker_version: str
    relevant_files: list[str] = Field(default_factory=list)
    evidence_refs: list[EvidenceRef] = Field(default_factory=list)
    facts: dict[str, dict]


class RawFinding(BaseModel):
    task_id: str
    interface_id: str
    scanner_id: str
    based_on_facts: bool = True
    evidence_ids: list[str] = Field(default_factory=list)
    findings: list[dict]


class CandidateFinding(BaseModel):
    candidate_id: str
    scan_id: str
    interface_id: str
    category: str
    normalized_title: str
    scanner_ids: list[str] = Field(default_factory=list)
    raw_finding_ids: list[str] = Field(default_factory=list)
    evidence_ids: list[str] = Field(default_factory=list)


class VerifiedFinding(BaseModel):
    scan_id: str
    interface_id: str
    category: str
    verdict: str
    final_severity: str
    confidence: str
    title: str
    summary: str
    evidence_ids: list[str] = Field(default_factory=list)
    evidence: list[str]
    source_files: list[str]
    recommendation: str
```

其中 `evidence_refs` 是第一版非常值得提前稳定下来的补充对象。它的作用不是把整段代码内联到 `facts` 里，而是让检查器输出“可定位、可复读、可追踪”的证据引用。后续 Scanner Agent 和 Verifier Agent 都优先按 `evidence_id` 取证，而不是让模型自己猜文件路径和行号。

这里建议再把边界说死一点：`EvidenceRef` 和 `available_evidence` 默认只保存“证据目录”，也就是 `evidence_id`、`span`、`reason`、`content_hash` 这类索引信息，不直接内联完整源码正文。真正的源码内容由 `read_evidence_span(evidence_id)` 在扫描或验证阶段按 `evidence_id` 受限地按需读取，而不是自由读取任意源码文件。

### 7.2 注册与发现链路的明确对象

除了概览文档里的五个主要对象，第一版还明确引入下面几类“注册与发现链路”对象，作为 `LeadOrchestrator`、脚本匹配和发现校验之间的固定契约：

- `ScannerDefinition`
- `ScanRequest`
- `ArchitectureProfile`
- `ScriptCapability`
- `ValidationReport`

```python
class ScannerDefinition(BaseModel):
    scanner_id: str
    name: str
    description: str
    prompt_path: str


class ScanRequest(BaseModel):
    scan_id: str
    project_root: str
    requested_categories: list[str]
    output_dir: str


class ArchitectureProfile(BaseModel):
    languages: list[str] = Field(default_factory=list)
    frameworks: list[str] = Field(default_factory=list)
    route_styles: list[str] = Field(default_factory=list)
    api_entrypoints: list[str] = Field(default_factory=list)
    openapi_sources: list[str] = Field(default_factory=list)
    service_roots: list[str] = Field(default_factory=list)
    confidence: float
    evidence: list[str] = Field(default_factory=list)


class ScriptCapability(BaseModel):
    kind: str
    languages: list[str] = Field(default_factory=list)
    frameworks: list[str] = Field(default_factory=list)
    route_styles: list[str] = Field(default_factory=list)
    input_mode: str


class ValidationReport(BaseModel):
    sampled_files: list[str] = Field(default_factory=list)
    checked_interfaces: int = 0
    matched: int = 0
    mismatched: int = 0
    missing: int = 0
    extra: int = 0
    precision: float | None = None
    recall_hint: float | None = None
    needs_regeneration: bool = False
```

这些对象不是“有空再补”的附属结构，而是发现链路能否闭环的前置条件。第一版需要明确按下面行为使用它们：

- `ScanRequest` 是一次扫描的唯一入口对象。CLI、HTTP API 或 CI Job 进入系统后，都先归一化成 `ScanRequest` 再交给 `LeadOrchestrator`。
- `ArchitectureProfile` 必须先于脚本匹配生成，并写入 `architecture_profile.json`。后续的脚本复用、脚本生成和结果复盘都依赖它。
- `ScriptCapability` 必须作为可复用 discovery 脚本的能力声明参与匹配，避免只靠文件名或目录名猜脚本适用范围。
- `ValidationReport` 必须参与 discovery 闭环决策。只要 `needs_regeneration=True`，`LeadOrchestrator` 就回到脚本修补或重生成阶段，而不是继续向下游传播低质量接口结果。
- `ScannerDefinition` 是注册表的稳定输出。后续任务绑定 scanner、加载 prompt 和聚合来源时都只依赖这个结构，不直接在运行时反复解析 markdown 文件。

### 7.3 运行时与协议层的明确对象

如果要把本文继续从“模块说明”推进到“运行时说明”，第一版就需要提前稳定几类对象。它们分别解决双层状态、事件流水和关键角色输出协议的问题。

第一类是运行级状态对象。它和 `ScanTask.status` 不是同一层语义：

- `ScanRunState` 负责回答“这次扫描整体进行到哪一个 phase 了”
- `ScanTask.status` 负责回答“某个接口任务当前做到哪一步了”

```python
class ScanRunState(BaseModel):
    scan_id: str
    status: str = "created"
    current_phase: str = "created"
    completed_phases: list[str] = Field(default_factory=list)
    last_successful_checkpoint: str | None = None
    last_event_id: str | None = None
    last_error: str | None = None
    started_at: str | None = None
    updated_at: str | None = None
    finished_at: str | None = None


class ScanEvent(BaseModel):
    event_id: str
    scan_id: str
    phase: str
    event_type: str
    task_id: str | None = None
    scanner_id: str | None = None
    status: str
    payload: dict[str, Any] = Field(default_factory=dict)
    created_at: str
```

第二类是关键 Agent 的结构化协议对象。它们的目标不是替代 `RawFinding` 和 `VerifiedFinding`，而是把 scanner、verifier 和脚本修补这几个高风险接口先约束住，不让它们退化成自由文本。

```python
class ScannerDecision(BaseModel):
    verdict: Literal["confirmed", "suspicious", "none", "insufficient_evidence"]
    category: str
    title: str
    summary: str
    referenced_evidence_ids: list[str] = Field(default_factory=list)
    rationale: list[str] = Field(default_factory=list)
    confidence: str
    follow_up: str | None = None


class VerifierDecision(BaseModel):
    verdict: Literal["confirmed", "discarded", "needs_review"]
    final_severity: str
    confidence: str
    title: str
    summary: str
    evidence_ids: list[str] = Field(default_factory=list)
    disagreement_note: str | None = None
    recommendation: str


class RepairResult(BaseModel):
    action: Literal["reused", "generated", "patched"]
    script_path: str
    validation_status: Literal["passed", "failed"]
    change_summary: str
    referenced_artifacts: list[str] = Field(default_factory=list)


class TaskFailureRecord(BaseModel):
    task_id: str
    stage: str
    error_type: str
    retryable: bool
    attempt: int
    message: str
    related_artifacts: list[str] = Field(default_factory=list)


class AgentRunRecord(BaseModel):
    scan_id: str
    task_id: str | None = None
    role: Literal["script_planner", "scanner", "verifier"]
    agent_name: str
    attempt_id: str
    model: str
    tool_profile: str
    allowed_tools: list[str] = Field(default_factory=list)
    status: Literal["running", "completed", "failed", "cancelled"]
    llm_call_count: int = 0
    tool_call_count: int = 0
    prompt_tokens: int = 0
    completion_tokens: int = 0
    transcript_path: str
    result_path: str | None = None
    started_at: str
    finished_at: str | None = None


class AgentTraceEvent(BaseModel):
    event_id: str
    scan_id: str
    task_id: str | None = None
    attempt_id: str
    role: str
    turn_index: int | None = None
    event_type: Literal[
        "llm_request",
        "llm_output",
        "tool_call",
        "tool_result",
        "context_compacted",
        "parse_error",
        "attempt_completed",
    ]
    payload: dict[str, Any] = Field(default_factory=dict)
    created_at: str
```

这里把边界再说清楚一点：

- `ScanRunState` 解决的是“整批扫描恢复到哪里”的问题
- `TaskFailureRecord` 解决的是“某个任务为什么失败、还能不能重试”的问题
- `ScannerDecision` / `VerifierDecision` 解决的是“scanner 和 verifier 必须按什么协议交结果”的问题
- `ScanEvent` 解决的是“阶段和任务之间发生了什么”的问题
- `AgentRunRecord` 解决的是“某次 agent attempt 到底用了哪个模型、调用了多少轮 LLM、用了哪些 tools、最终如何结束”的问题
- `AgentTraceEvent` 解决的是“这次 attempt 内部每一步到底发生了什么”的问题

这些对象在实现里也需要对应到明确行为，而不是停留在“推荐补充”的层面：

- `ScanRunState` 必须落盘为运行级检查点，并在阶段切换时立即刷新，作为 `resume` 的首选恢复入口。
- `ScanEvent` 必须采用追加写入的事件流方式记录关键阶段、任务开始/完成、重试和失败，不能只靠最终状态倒推过程。
- `ScannerDecision` 和 `VerifierDecision` 必须作为 Agent 的结构化输出协议。自由文本可以存在，但只能作为 `summary` 或 `rationale` 的补充，不能替代协议字段。
- `RepairResult` 必须记录脚本是复用、生成还是修补得到的，以及当前校验是否通过，便于后续复盘 discovery 质量。
- `TaskFailureRecord` 必须在任务失败时落盘，并携带 `retryable`、`attempt` 和相关产物引用，供 `TaskManager` 和 `resume` 精确决策。
- `AgentRunRecord` 必须在每次 Script Planner、scanner、verifier 尝试启动时创建，在结束时补齐 token、耗时、调用次数和最终状态，不能只在失败时临时打日志。
- `AgentTraceEvent` 必须覆盖 LLM 原始输出、tool 调用参数、tool 结果摘要和压缩事件；如果正文过长，可以转存 sidecar artifact，但事件流里必须保留引用关系。

## 8. Scanner 定义与 Prompt 文件契约

概览文档已经确定扫描器采用单文件定义，这里继续保持最小 frontmatter，只在文件头声明 `name` 和 `description` 两个字段。

### 8.1 推荐格式

```md
---
name: authorization
description: 检查接口是否存在鉴权缺失、对象级授权缺失或越权风险
---

你是一个专门分析鉴权与越权问题的扫描子智能体。

要求：
- 只分析单个接口
- 优先依据 facts 和相关代码片段判断
- 输出 confirmed、suspicious、none 三种结论之一
- 输出必须满足 `ScannerDecision` 协议
- 必须给出证据和修复建议
```

### 8.2 `registry/loader.py` 建议职责

`registry/loader.py` 只做三件事：

- 扫描 `prompts/scanners/*.md`
- 解析 frontmatter
- 基于文件名补齐 `scanner_id` 和 `prompt_path`，返回 `dict[str, ScannerDefinition]`

它不负责：

- 调用 LLM
- 读取完整 prompt 正文给模型
- 校验任务事实是否充分

真正执行时由 `scanner_executor.py` 再读取正文。

### 8.3 Frontmatter 校验建议

最小校验规则如下：

- `name` 必填
- `description` 必填
- 文件名和 `name` 不一致时，以文件名作为 `scanner_id`
- 缺失正文时视为非法 scanner

## 9. `tools` 设计与定义

这一节是实现时最容易被忽略、但后面最难返工的部分。第一版建议把“暴露给 LLM 的工具”严格收敛为三组固定 profile，而不是为每个提示词临时拼一套工具集：

- Script Planner tools
- Scanner Agent tools
- Verifier Agent tools

这里有一个边界需要明确：`LeadOrchestrator` 本身仍然是 Python 编排器，不建议把主流程重新包装成“Lead Agent + 一组控制面 tools”。注册表加载、任务调度、检查器运行、聚合、结果落盘这些步骤都直接由 Python 服务调用完成。只有在“脚本缺失或脚本需要修复”这类局部场景下，才启动一个小型 Script Planner Agent。

每组工具集在一次运行中保持稳定，角色切换只切换 profile，不动态增删单个工具。

### 9.1 设计原则

- 默认只读业务代码。扫描系统第一版不应允许 Agent 直接修改仓库中的业务源码。
- 输入输出结构化。工具参数必须是 schema 化对象，不要依赖自由文本。
- 工具职责单一。一个工具只做一件明确的事情。
- Python 优先。凡是能由 Python 稳定完成的工作，不交给 Agent 推理。
- 控制面内聚。主流程的状态推进、重试和落盘由 `LeadOrchestrator` 直接调用 Python 服务完成，而不是交给 Agent 通过 tool loop 回调。
- 基础工具与领域工具分层。先实现 `safe_path`、`read_file`、`write_file`、`edit_file` 这类基础原语，再按 role 暴露子集，不要让每个 Agent 都直接拿到同一套通用能力。
- 证据按 ID 访问。Agent 读取代码证据时优先传 `evidence_id`，不要暴露“任意文件路径 + 任意行号”的自由读取接口。
- 写能力按目录收口。即使开放 `write_file` / `edit_file`，也只允许写 `scripts/`、`artifacts/generated/`、运行产物目录，不允许改业务代码。
- 工具数量适中。第一版够用即可，避免把 action space 做得过大。

### 9.2 基础工具层

参考 [s_full-reference-agent.md](../../docs/zh/s_full-reference-agent.md) 的思路，这个项目也建议保留一层“最基础的工具原语”。不过这里的用法和通用 agent 不完全一样：这些基础工具首先是运行时底座，其次才是某些角色可以见到的 tool，不应该默认下放给所有 Agent。

推荐保留的最小基础工具如下：

| tool | 作用 | 输入 | 输出 |
|------|------|------|------|
| `read_file` | 读取工作区内文本文件 | `path`, `limit?` | 文本内容 |
| `write_file` | 写入完整文件 | `path`, `content` | 写入确认 |
| `edit_file` | 对文件做局部替换 | `path`, `old_text`, `new_text` | 修改确认 |

这里有两个边界建议明确：

- `read_file` 是通用底座能力，但是否暴露给某个 Agent，要看 role。
- `write_file` 和 `edit_file` 只建议暴露给 Script Planner，并且路径必须受 `safe_path()` 和目录白名单限制。
- 第一版不建议直接开放通用 `bash`。涉及执行时，优先收敛为 `run_python_entry` 这种更窄的执行接口。

例如可以先定义基础 handler 和基础 schema：

```python
BASE_TOOL_HANDLERS = {
    "read_file": handle_read_file,
    "write_file": handle_write_file,
    "edit_file": handle_edit_file,
}

BASE_FILE_TOOL_DEFS = [
    {
        "name": "read_file",
        "description": "Read a text file inside the sandboxed workspace.",
        "input_schema": {
            "type": "object",
            "properties": {
                "path": {"type": "string"},
                "limit": {"type": "integer", "minimum": 1},
            },
            "required": ["path"],
        },
    },
    {
        "name": "write_file",
        "description": "Write a full file under allowed script or artifact directories.",
        "input_schema": {
            "type": "object",
            "properties": {
                "path": {"type": "string"},
                "content": {"type": "string"},
            },
            "required": ["path", "content"],
        },
    },
    {
        "name": "edit_file",
        "description": "Replace a specific text range in an allowed file.",
        "input_schema": {
            "type": "object",
            "properties": {
                "path": {"type": "string"},
                "old_text": {"type": "string"},
                "new_text": {"type": "string"},
            },
            "required": ["path", "old_text", "new_text"],
        },
    },
]
```

### 9.3 Script Planner tools

Script Planner 只在两个很窄的场景下介入：

- 按 `ArchitectureProfile` 没有找到合适的复用脚本
- 接口抽样校验失败，需要修补或重写 Python 发现脚本

它不负责任务调度，也不负责触发完整扫描状态机。架构识别、脚本匹配和抽样校验默认都由 Python 服务完成，不建议第一版再引入一个单独的“架构分析 subagent”。

| tool | 作用 | 输入 | 输出 |
|------|------|------|------|
| `read_file` | 查看已有脚本、配置或日志 | `path`, `limit?` | 文本内容 |
| `write_file` | 落地新脚本 | `path`, `content` | 写入确认 |
| `edit_file` | 修补已有脚本 | `path`, `old_text`, `new_text` | 修改确认 |
| `find_reusable_script` | 基于架构画像搜索已有脚本 | `kind`, `project_root`, `architecture_profile_path` | 脚本路径或空 |
| `generate_python_script` | 生成或修正脚本 | `kind`, `requirements`, `output_path` | 生成结果 |
| `run_python_entry` | 执行脚本 | `script_path`, `args`, `cwd` | stdout、stderr、exit_code |
| `load_artifact_json` | 读取 `json/jsonl` 产物 | `path` | 结构化对象 |

这里的推荐实现方式是“基础文件工具 + 少量领域工具”组合使用：

- 先由 Python 服务写出 `architecture_profile.json`、`script_match.json`、`validation_report.json`。
- Script Planner 再用 `load_artifact_json` 读取这些中间产物。
- 用 `find_reusable_script` 复核是否还有其他脚本可以复用。
- 用 `read_file` 查看已有脚本或失败日志细节。
- 用 `write_file` / `edit_file` 把新脚本或修补内容真正落到 `scripts/` 或 `artifacts/generated/`。
- 用 `run_python_entry` 执行并验证脚本。
- `generate_python_script` 可以保留为一个 convenience tool，用于把“生成脚本文本”这类高频动作收敛到单个 handler；但即使保留，也不应替代基础文件工具层。

下面这些动作不建议定义成 tool，而应作为 `LeadOrchestrator` 的普通 Python 服务调用：

- 加载扫描器注册表
- 分析项目架构
- 对发现结果做抽样校验
- 对任务运行 checker pipeline
- 启动 scanner executor / verifier executor
- 聚合原始发现
- 写入运行产物

建议直接在 `src/code_scan_agent/agents/tools.py` 中定义 Script Planner 的工具 schema。例如：

```python
SCRIPT_PLANNER_TOOL_DEFS = [
    *BASE_FILE_TOOL_DEFS,
    {
        "name": "find_reusable_script",
        "description": "Search an existing Python script or CLI command that can be reused for the current architecture.",
        "input_schema": {
            "type": "object",
            "properties": {
                "kind": {"type": "string", "enum": ["discovery", "task_builder"]},
                "project_root": {"type": "string"},
                "architecture_profile_path": {"type": "string"},
            },
            "required": ["kind", "project_root", "architecture_profile_path"],
        },
    },
    {
        "name": "generate_python_script",
        "description": "Generate or repair a Python script for discovery or task building.",
        "input_schema": {
            "type": "object",
            "properties": {
                "kind": {"type": "string", "enum": ["discovery", "task_builder"]},
                "requirements": {"type": "array", "items": {"type": "string"}},
                "output_path": {"type": "string"},
            },
            "required": ["kind", "requirements", "output_path"],
        },
    },
    {
        "name": "run_python_entry",
        "description": "Run a Python script and return structured execution results.",
        "input_schema": {
            "type": "object",
            "properties": {
                "script_path": {"type": "string"},
                "args": {"type": "array", "items": {"type": "string"}},
                "cwd": {"type": "string"},
                "timeout_seconds": {"type": "integer", "minimum": 1},
            },
            "required": ["script_path", "args", "cwd"],
        },
    },
    {
        "name": "load_artifact_json",
        "description": "Load a JSON or JSONL artifact generated during planning.",
        "input_schema": {
            "type": "object",
            "properties": {
                "path": {"type": "string"},
            },
            "required": ["path"],
        },
    },
]
```

### 9.4 Scanner Agent tools

Scanner Agent 不应该拥有“搜索全仓库”和“任意执行脚本”的能力。它只应看到与当前任务直接相关的上下文，而且代码证据要通过 `evidence_id` 精确读取，因此建议工具严格收敛为：

| tool | 作用 | 输入 | 输出 |
|------|------|------|------|
| `read_task_context` | 读取当前任务事实包 | `task_id` | `ScanTask`、`TaskFacts`、接口元数据、`available_evidence` |
| `read_evidence_span` | 按证据 ID 读取代码片段 | `evidence_id` | `EvidenceRef` + 精确代码片段 |
| `submit_scanner_result` | 提交结构化扫描结果 | `task_id`, `scanner_id`, `decision: ScannerDecision` | 确认回执 |

其中 `read_task_context()` 返回的 `available_evidence` 应被理解为“证据目录”而不是“证据正文”。Scanner 先看到有哪些证据可用，再按需要调用 `read_evidence_span(evidence_id)` 读取具体源码片段。

如果 Python 检查器做得足够好，Scanner Agent 实际上通常只需要：

- 一次 `read_task_context`
- 零到三次 `read_evidence_span`
- 一次 `submit_scanner_result`

如果 Agent 经常感觉“证据不够看”，优先改进 checker 和 `evidence_refs` 产出，而不是回头开放全仓库搜索。

### 9.5 Verifier Agent tools

Verifier Agent 的工作是裁决，不是重新扫描。它应读取聚合后的候选对象，并在必要时按 `evidence_id` 复读原始证据，而不是消费一层层摘要后的二手结论。

| tool | 作用 | 输入 | 输出 |
|------|------|------|------|
| `read_candidate_group` | 读取聚合后的候选发现 | `candidate_id` | `CandidateFinding` + 分组后的原始发现 |
| `read_evidence_span` | 按证据 ID 读取原始证据 | `evidence_id` | `EvidenceRef` + 精确代码片段 |
| `submit_verified_finding` | 提交最终裁决 | `candidate_id`, `decision: VerifierDecision` | 确认回执 |

和 Scanner 一样，Verifier 也不直接拿到完整源码上下文，而是先通过候选结果知道“应该复核哪些 `evidence_id`”，再按需调用 `read_evidence_span()` 获取原始代码。

### 9.6 Tool dispatch 实现建议

可以沿用 [s02-tool-use.md](../../docs/zh/s02-tool-use.md) 里的 dispatch map 思路，把所有 handler 注册到统一映射表，再由 role 白名单决定可见范围：

```python
TOOL_HANDLERS = {
    **BASE_TOOL_HANDLERS,
    "find_reusable_script": handle_find_reusable_script,
    "generate_python_script": handle_generate_python_script,
    "run_python_entry": handle_run_python_entry,
    "load_artifact_json": handle_load_artifact_json,
    "read_task_context": handle_read_task_context,
    "read_evidence_span": handle_read_evidence_span,
    "submit_scanner_result": handle_submit_scanner_result,
    "read_candidate_group": handle_read_candidate_group,
    "submit_verified_finding": handle_submit_verified_finding,
}
```

然后按 agent role 裁剪允许暴露的工具名集合。`LeadOrchestrator` 本身不在这个白名单体系里，因为它不是靠 tool loop 推进主流程的：

```python
SCRIPT_PLANNER_ALLOWED_TOOLS = {
    "read_file",
    "write_file",
    "edit_file",
    "find_reusable_script",
    "generate_python_script",
    "run_python_entry",
    "load_artifact_json",
}

SCANNER_ALLOWED_TOOLS = {
    "read_task_context",
    "read_evidence_span",
    "submit_scanner_result",
}

VERIFIER_ALLOWED_TOOLS = {
    "read_candidate_group",
    "read_evidence_span",
    "submit_verified_finding",
}
```

这里的关键点不是“工具越多越强”，而是“让 Python 直接做控制面，让 Agent 只暴露必要动作”。

## 10. Python 执行层的实现边界

### 10.1 `architecture/analyzer.py`

这个模块负责在脚本匹配前先识别当前仓库的架构画像。第一版建议完全由 Python 实现，不单独引入 subagent。建议职责包括：

- 识别项目使用的语言和框架
- 识别路由注册风格，例如 decorator、central router、OpenAPI-first
- 定位 API 入口文件、路由目录和服务根目录
- 判断是否是 monorepo、多服务或混合框架项目
- 输出 `ArchitectureProfile`

推荐优先使用静态、可解释的规则：

- 文件扩展名和目录分布
- 依赖清单，例如 `package.json`、`pyproject.toml`、`pom.xml`
- 框架特征导入，例如 `fastapi`, `express`, `gin`, `spring-web`
- 路由注册关键字和装饰器模式
- 已存在的 OpenAPI/Swagger 文件

建议把结果写入 `architecture_profile.json`，供脚本匹配、脚本生成和后续复盘复用。

### 10.2 `discovery/reuse.py`

这个模块负责判断仓库里是否已经存在可复用的接口发现能力。这里不建议“盲搜”，而应以 `ArchitectureProfile` 为输入做匹配。建议实现为“两层判断”：

1. 先读取脚本能力声明，判断它是否覆盖当前架构
2. 如果脚本没有显式声明，再回退到启发式搜索

- 搜索 `scripts/`、`tools/`、`bin/`
- 搜索脚本旁边的能力声明，例如同名 `.meta.json`
- 比对 `languages`、`frameworks`、`route_styles`
- 搜索文件名包含 `discover`, `route`, `interface`, `swagger`
- 搜索命令行入口中是否有导出 OpenAPI 或路由的脚本
- 搜索历史扫描目录中是否有可复用脚本

建议稳定脚本带一个简短的能力声明，避免只能靠文件名猜。例如：

```json
{
  "kind": "discovery",
  "languages": ["python"],
  "frameworks": ["fastapi"],
  "route_styles": ["decorator"],
  "input_mode": "source_scan"
}
```

返回值建议为：

```python
class ReusableScriptMatch(BaseModel):
    kind: str
    path: str
    confidence: float
    reason: str
    matched_frameworks: list[str] = Field(default_factory=list)
    matched_route_styles: list[str] = Field(default_factory=list)
```

### 10.3 `discovery/generator.py`

只有在下面两种情况下才调用该模块：

- 没有找到匹配当前架构的可复用脚本
- `validation_report.json` 显示发现结果和源码偏差过大，需要重生成脚本

它的职责是：

- 根据 `ArchitectureProfile` 生成 `discover_interfaces.py`
- 根据 `ValidationReport` 对脚本进行最小修正
- 把脚本写入 `artifacts/generated/`

这里不要让 Agent 直接生成最终接口结果，而是只生成脚本。一个更稳的持久化策略是：

1. 新脚本先写入 `artifacts/generated/`
2. 通过一次或多次抽样校验后，仍然稳定的脚本再提升到 `scripts/`
3. 提升时补齐能力声明，方便后续按架构复用

### 10.4 `discovery/runner.py`

`runner.py` 负责真正执行脚本，并把输出标准化成 `InterfaceRecord` 列表。建议流程如下：

1. 调用 `CommandRunner`
2. 捕获退出码、超时和 stderr
3. 解析脚本输出文件
4. 做字段补齐与去重
5. 写入 `interfaces.json`

### 10.5 `discovery/validator.py`

这个模块负责在接口提取后做抽样验证，确认 `interfaces.json` 和实际代码中的接口是否基本一致。建议流程如下：

1. 基于 `ArchitectureProfile` 选取若干高价值文件作为样本
2. 优先抽取路由入口、控制器和 handler 聚集文件
3. 从源码中解析接口方法、路径、handler 和行号线索
4. 将抽样结果与 `interfaces.json` 对比
5. 输出 `ValidationReport`
6. 如果偏差超过阈值，则触发脚本修补或重生成

抽样不是为了证明“100% 正确”，而是为了尽快发现两类问题：

- 发现脚本明显漏掉整类接口
- 发现脚本提取出的 `method/path/file_path/line` 和真实源码不一致

### 10.6 `planning/task_builder.py`

任务生成建议完全由 Python 完成。核心逻辑包括：

- 根据 `interfaces.json` 去重
- 绑定 `requested_categories`
- 生成 `task_id`
- 初始化状态和重试计数
- 写入 `tasks.json`

推荐生成规则：

```python
task_id = f"{scan_id}:{interface.method}:{interface.path}:{','.join(categories)}"
```

如果担心路径过长，可以再做哈希压缩。

### 10.7 `runtime/`

`runtime/` 建议专门承接所有“执行层通用问题”，避免这些细节散落在 orchestrator 和 agent executor 中。

建议职责拆分如下：

- `runtime/command.py`
  - 统一封装 `subprocess` 调用
  - 处理超时、stdout/stderr 截断、退出码
  - 返回结构化 `CommandResult`
- `runtime/workspace.py`
  - 负责路径归一化和工作区沙箱
  - 提供 `read_source_span()`、`safe_join()`、`resolve_evidence_ref()` 等底层能力
  - 避免 Agent 工具直接读取工作区外路径
- `runtime/retry.py`
  - 封装指数退避、最大重试次数、可重试异常判断
  - 给脚本执行和 LLM 请求复用

可以先定义一个通用命令执行结果：

```python
class CommandResult(BaseModel):
    command: list[str]
    cwd: str
    exit_code: int
    stdout: str
    stderr: str
    duration_ms: int
    timed_out: bool = False
```

## 11. 检查器、扫描器与验证器如何衔接

### 11.1 `checkers/base.py`

建议把所有检查器抽象成统一协议：

```python
class BaseChecker(Protocol):
    checker_id: str

    def run(
        self,
        task: ScanTask,
        project_root: str,
    ) -> dict: ...
```

然后由 `CheckerRunner` 统一调度：

```python
class CheckerRunner:
    def __init__(self, checkers: list[BaseChecker]):
        self.checkers = checkers

    def run_for_task(self, task: ScanTask, project_root: str) -> TaskFacts:
        merged_facts = {}
        relevant_files = []
        evidence_refs = []
        for checker in self.checkers:
            output = checker.run(task, project_root)
            merged_facts[checker.checker_id] = output.get("facts", {})
            relevant_files.extend(output.get("relevant_files", []))
            evidence_refs.extend(output.get("evidence_refs", []))
        return TaskFacts(
            task_id=task.task_id,
            interface_id=task.interface_id,
            checker_version="v1",
            relevant_files=sorted(set(relevant_files)),
            evidence_refs=evidence_refs,
            facts=merged_facts,
        )
```

第一版建议至少实现这几类检查器：

- `auth_checker.py`
- `input_checker.py`
- `sink_checker.py`
- `callgraph.py`

### 11.1.1 checker 的职责边界

实现时建议把 checker 明确定义为“面向单个接口的事实提取器”，而不是“小型漏洞裁决器”。它的职责只有三类：

- 以 `task.target.file_path + line` 为入口，定位当前接口直接相关的代码范围
- 提取结构化事实，例如参数来源、鉴权线索、危险 sink、调用链节点、相关文件
- 产出可回溯的 `evidence_refs`，把后续 Agent 需要复读的证据提前编号

它不负责：

- 直接输出 `confirmed` / `suspicious` / `none`
- 直接决定漏洞严重性
- 允许模型自由搜索全仓库补证

换句话说，checker 更像“为 scanner 准备事实包”，scanner 再基于这些事实做语义判断。

### 11.1.2 一个可直接实现的 checker 输出契约

为了让不同 checker 可以稳定合并，建议每个 `run()` 都返回统一结构：

```python
class CheckerOutput(TypedDict):
    facts: dict[str, Any]
    relevant_files: list[str]
    evidence_refs: list[EvidenceRef]
```

其中：

- `facts` 放当前 checker 自己提取出的结构化字段
- `relevant_files` 放后续可能需要复读的文件路径
- `evidence_refs` 放精确到行号的证据引用

推荐再补两个小工具函数，统一证据 ID 和证据对象生成规则：

```python
import hashlib


def build_evidence_id(task_id: str, checker_id: str, kind: str, span: CodeSpan) -> str:
    raw = f"{task_id}:{checker_id}:{kind}:{span.file_path}:{span.start_line}:{span.end_line}"
    return hashlib.sha1(raw.encode("utf-8")).hexdigest()[:16]


def build_evidence_ref(
    task_id: str,
    checker_id: str,
    kind: str,
    span: CodeSpan,
    reason: str,
    content: str,
) -> EvidenceRef:
    return EvidenceRef(
        evidence_id=build_evidence_id(task_id, checker_id, kind, span),
        kind=kind,
        span=span,
        source=checker_id,
        reason=reason,
        content_hash=hashlib.sha1(content.encode("utf-8")).hexdigest(),
    )
```

这样可以保证同一段代码在不同运行中得到稳定 ID，后续 `read_evidence_span(evidence_id)` 也更容易实现。

### 11.1.3 checker 如何获取事实依据

checker 的事实依据建议固定来自下面几类来源，而不是由 Agent 在扫描阶段临时猜测：

1. 接口发现阶段产出的入口元数据，例如 `method`、`path`、`file_path`、`line`、`handler`、`auth_hint`
2. 当前入口函数本身的源码片段
3. 从入口继续展开的一到两跳调用链片段，例如 handler -> service -> repo
4. 框架约定位置中的鉴权与校验线索，例如 decorator、中间件、路由注册、schema 定义
5. 危险 sink 或敏感操作附近的源码片段，例如 SQL 执行、文件读写、进程执行、外部请求

推荐按固定步骤实现：

1. 以 `task.target.file_path` 和 `task.target.line` 定位入口函数或 handler
2. 使用 AST、语法树库或受控正则，提取入口函数内部的参数读取、调用表达式和装饰器信息
3. 沿着直接调用继续展开一到两跳，定位 service、repo、DAO 等关键节点
4. 对每个关键节点生成 `CodeSpan`
5. 用 `read_source_span()` 读取精确源码内容，并生成 `EvidenceRef`
6. 把抽取结论写入 `facts`，把文件路径汇总到 `relevant_files`

这里的关键不是“覆盖全仓库”，而是“围绕当前接口形成一条足够短、但足够可复读的证据链”。

### 11.1.4 推荐的四类 checker 落地方式

第一版的四个 checker 可以按下面的边界实现：

| checker | 重点提取内容 | 常见事实字段 |
|------|------|------|
| `auth_checker.py` | 鉴权 decorator、中间件、会话对象、资源归属校验 | `auth_middleware`、`principal_source`、`ownership_check_found` |
| `input_checker.py` | `path/query/body/header` 参数来源、校验器、schema、类型转换 | `input_sources`、`validated_fields`、`missing_validation_fields` |
| `sink_checker.py` | SQL、命令执行、文件访问、模板渲染、外部请求等 sink | `sink_calls`、`dangerous_apis`、`tainted_arguments` |
| `callgraph.py` | handler 到 service/repo 的最小调用链和相关文件 | `call_chain`、`entry_function`、`related_symbols` |

一个比较实用的分工方式是：

- `callgraph.py` 先负责把“会看到哪些文件和函数”定出来
- 其他 checker 在这条最小调用链基础上各自提取专属事实
- `CheckerRunner` 最后把这些结果合并成单个 `TaskFacts`

### 11.1.5 `auth_checker.py` 的最小实现示例

如果先实现一个最小可用版本，最值得优先落地的是 `auth_checker.py`。推荐流程如下：

1. 根据 `task.target.file_path + line` 定位 handler
2. 读取 handler 所在函数的 decorator、middleware、参数列表
3. 搜索函数体内是否读取 `current_user`、`session`、`ctx.user`、`request.user` 等主体信息
4. 搜索是否把 `body.userId`、`path.userId`、`query.userId` 之类客户端字段直接传给 service/repo
5. 沿调用链继续查找是否存在 `owner_id = current_user.id`、`where(id=..., owner_id=...)` 一类资源归属限制
6. 为“入口函数”“主体来源”“客户端 userId 来源”“缺失 owner 条件的更新/查询”分别产出 `EvidenceRef`

可以先把输出做成下面这种形状：

```python
class AuthChecker:
    checker_id = "auth"

    def run(self, task: ScanTask, project_root: str) -> dict:
        entry_span = locate_handler_span(task.target.file_path, task.target.line)
        entry_code = read_source_span(project_root, entry_span)
        call_chain = collect_direct_calls(project_root, entry_span, depth=2)
        auth_markers = find_auth_markers(entry_code, call_chain)
        owner_checks = find_ownership_checks(call_chain)

        evidence_refs = [
            build_evidence_ref(
                task.task_id,
                self.checker_id,
                "handler",
                entry_span,
                "接口入口函数",
                entry_code,
            ),
        ]

        evidence_refs.extend(auth_markers.evidence_refs)
        evidence_refs.extend(owner_checks.evidence_refs)

        return {
            "facts": {
                "entry_function": auth_markers.entry_function,
                "auth_middleware": auth_markers.middleware_names,
                "principal_source": auth_markers.principal_source,
                "ownership_check_found": owner_checks.found,
                "ownership_check_locations": owner_checks.locations,
            },
            "relevant_files": sorted({span.file_path for span in [entry_span, *call_chain.spans]}),
            "evidence_refs": evidence_refs,
        }
```

这个版本即使还不够聪明，也已经能稳定回答几个关键问题：

- 这个接口入口在哪里
- 看到了哪些鉴权线索
- 主体身份从哪里来
- 客户端可控 ID 是否直接进入业务调用
- 调用链里有没有明确的资源归属校验

### 11.1.6 事实依据如何流入 scanner 和 verifier

checker 产出的事实不应该停留在日志里，而应作为后续 Agent 的唯一主证据来源。推荐链路是：

1. `CheckerRunner` 为每个任务生成 `TaskFacts`
2. `TaskFacts` 写入 `task_facts.jsonl`
3. `read_task_context(task_id)` 返回 `facts`、`relevant_files`、`available_evidence`
4. `read_evidence_span(evidence_id)` 通过 `resolve_evidence_ref()` 读取原始代码片段
5. scanner 只提交 `referenced_evidence_ids`
6. verifier 再按 `evidence_id` 复读原始证据并做最终裁决

其中第 3 步和第 4 步的分工很关键：

- 第 3 步返回的是证据目录与结构化事实，告诉 Agent“有哪些证据可以看”
- 第 4 步才返回具体源码正文，告诉 Agent“这段证据的原始内容是什么”

这样可以避免在 `read_task_context()` 阶段一次性塞入过多代码片段，同时保留按需复读原始证据的能力。

这样“事实依据”的来源就非常清晰：

- 不是 scanner 自己搜索出来的
- 不是 verifier 重新猜出来的
- 而是 Python checker 围绕当前接口预先提取并编号的第一手代码证据

如果后续经常出现“scanner 觉得证据不够”，优先补的是 checker 的调用链展开、`CodeSpan` 选择和 `evidence_refs` 质量，而不是把工具重新放宽到全仓库搜索。

### 11.2 `agents/scanner_executor.py`

`scanner_executor.py` 的核心职责是：

- 读取 `ScannerDefinition`
- 拼接 system prompt 与任务上下文
- 启动隔离 Agent
- 解析 `ScannerDecision`
- 写入 `findings.raw.jsonl`

建议输入上下文只包含：

- 当前接口元数据
- 当前任务 facts
- 由 checker 预先产出的 `available_evidence`（证据目录，不含完整正文）
- 最多若干个预加载代码片段
- 当前 scanner 的 prompt 正文

其中额外代码片段应优先来自 `evidence_refs`，而不是由 Agent 自己指定任意文件路径和行号。不要把其他任务结果塞进来。

### 11.2.1 `agents/isolation.py`

`isolation.py` 建议专门负责“一个任务 + 一个 scanner = 一个独立上下文”的隔离策略。它至少要保证：

- 每个扫描任务拥有独立消息历史
- 不复用其他任务的推理过程和 tool result
- 每次只注入当前 scanner 的 prompt 正文
- 对可注入的文件片段数量和总行数做上限控制
- retry / resume 后能够重建角色身份、工具边界和输出协议

一个简单的隔离上下文对象可以是：

```python
class IsolatedAgentContext(BaseModel):
    task_id: str
    scanner_id: str
    attempt_id: str
    role_identity: str
    system_prompt: str
    facts: dict
    available_evidence: list[EvidenceRef]
    preloaded_snippets: dict[str, str]
    allowed_tools: list[str]
    output_contract: str
    continuity_summary: str | None = None
```

这样 `scanner_executor.py` 只负责组装输入和解析输出，真正的上下文隔离规则由 `isolation.py` 收敛维护。

### 11.2.2 上下文预算、压缩与 transcript

这里建议明确写出一个轻量上下文治理策略，否则“任务级隔离”在实现中很容易退化成“每个任务各自堆长对话”。

可以沿用参考实现中的分层思路，但做成更适合扫描任务的版本：

- 小清理：优先清除过旧的 `tool_result`、重复日志和已经落盘的长代码片段
- 大压缩：当消息长度或总代码行数超过阈值时，把完整对话写入 transcript，再生成 continuity summary
- 结果回注：压缩后只把继续执行真正需要的最小上下文重新注入当前任务

建议至少保留下面三类阈值：

- 最大消息轮数，例如 8 到 12 轮
- 最大预加载代码行数，例如 200 到 400 行
- 最大上下文 token 预算，例如命中模型窗口的 60% 到 70% 时开始压缩

推荐把每次 scanner / verifier 尝试的完整历史落到：

```text
artifacts/runs/<scan_id>/agent_runs/<task_id>/<role>/<attempt_id>.transcript.jsonl
```

这个 transcript 不应该只记录“最后一句模型回复”，而应该按事件流记录完整 attempt，至少包括：

- `llm_request`：本轮发送给模型的消息摘要、system prompt 版本、tool profile、token 预算；必要时附完整 prompt 的 artifact 路径。
- `llm_output`：原始 assistant 文本、tool call block、`stop_reason`、模型名、token 用量和耗时。
- `tool_call`：tool 名称、结构化参数、`call_id`、发起时刻。
- `tool_result`：成功或失败状态、结果摘要、耗时，以及原始输出正文或 sidecar artifact 路径。
- `context_compacted`：压缩前后 token 估算、丢弃了哪些历史、保留了哪些 continuity 信息。
- `attempt_completed`：解析出的 `ScannerDecision` / `VerifierDecision`、退出原因、是否建议重试。

如果担心 transcript 过大，建议遵循一个简单原则：元数据始终进 `transcript.jsonl`，超长正文按 sidecar 文件落盘并在事件里引用；不要只保留汇总统计而丢掉原始 LLM 输出和 tool 调用细节，否则后面很难做误报复盘和 prompt/tool 优化。

压缩后的活跃上下文只保留：

- 当前角色身份
- 当前任务目标
- 结构化 facts
- `available_evidence`
- 最近几次有效 tool result
- 一段 `continuity_summary`

这样可以把“完整可追溯历史”和“继续执行所需最小上下文”分开管理，避免隔离 Agent 在多次 retry 后越跑越重。

### 11.2.3 retry / resume 时的 identity re-injection

任务恢复时，最容易丢的不是 `facts`，而是角色边界。也就是说，模型可能记得“我在分析某个接口”，却忘了“我是 scanner 还是 verifier、我能用哪些工具、我的输出必须长什么样”。

因此建议在每次新 attempt 启动时，都重新注入一段稳定的 identity block，至少包含：

- 当前角色，例如 `scanner` 或 `verifier`
- 当前任务标识，例如 `scan_id`、`task_id`、`scanner_id`
- 当前允许工具集合
- 明确的 non-goals，例如“不允许自由搜索全仓库”“不允许跳过 evidence_id”
- 当前输出协议，例如 `ScannerDecision` 或 `VerifierDecision`

如果某次 attempt 因上下文压缩或进程中断而恢复，建议按下面顺序重建上下文：

1. 注入 identity block
2. 注入 `continuity_summary`
3. 注入 `facts` 与 `available_evidence`
4. 恢复最近少量关键 tool result

这样做的目的不是“还原完整思考过程”，而是“让新 attempt 在最短上下文里重新站稳角色”。

### 11.3 `aggregation/`

聚合层建议至少拆成三个文件：

- `merger.py`
- `deduper.py`
- `ranker.py`

可以按如下键做第一层归并：

```text
(interface_id, category, normalized_title)
```

然后补充：

- 命中次数
- 来自哪些 scanner
- 证据条数
- `evidence_ids`
- `raw_finding_ids`
- 严重级别上界

聚合完成后输出 `findings.candidates.json`，再交给验证 Agent。

### 11.4 `agents/verifier_executor.py`

验证 Agent 只接收候选结果和必要证据。它不再运行接口发现和任务事实提取。输入建议为：

- 聚合后的 `CandidateFinding`
- 按 `evidence_id` 可复读的原始证据
- 所属接口基本元数据

输出建议统一成 `VerifierDecision`，再映射为 `VerifiedFinding` 落盘，并显式保留 `evidence_ids`，保证结论可以回溯到具体证据。

## 12. 产物目录与文件契约

建议每次扫描目录固定如下：

```text
artifacts/runs/<scan_id>/
├── run_state.json
├── events.jsonl
├── scanner_registry.json
├── architecture_profile.json
├── script_match.json
├── interfaces.json
├── validation_report.json
├── tasks.json
├── task_facts.jsonl
├── findings.raw.jsonl
├── findings.candidates.json
├── findings.final.jsonl
├── summary.json
├── agent_runs/
│   └── <task_id>/
│       └── <role>/
│           ├── attempt-001.context.json
│           ├── attempt-001.transcript.jsonl
│           ├── attempt-001.metrics.json
│           └── attempt-001.result.json
└── logs/
    ├── architecture.log
    ├── discovery.log
    ├── validation.log
    ├── checker.log
    ├── scanner.log
    └── verifier.log
```

### 12.1 `run_state.json`

保存本次扫描的运行级状态。它和 `tasks.json` 配合使用：

- `run_state.json` 回答“整批扫描现在在哪个 phase”
- `tasks.json` 回答“每个接口任务现在在哪个 stage”

建议至少保留 `current_phase`、`completed_phases`、`last_successful_checkpoint`、`last_event_id`、`last_error` 这些字段。

### 12.2 `events.jsonl`

保存阶段切换和关键任务事件，是排查“为什么停在这里”“为什么重试了”“为什么 resume 从这里继续”的第一入口。推荐事件类型至少包括：

- `phase_started`
- `phase_completed`
- `task_started`
- `task_facts_ready`
- `task_completed`
- `task_failed`
- `agent_attempt_started`
- `agent_attempt_completed`
- `retry_scheduled`
- `verification_completed`

和只看最终产物相比，`events.jsonl` 更适合做恢复判断、性能分析和误报复盘。

### 12.3 `architecture_profile.json`

保存本次扫描识别出的项目架构画像，供脚本匹配、脚本生成和复盘使用。

### 12.4 `script_match.json`

保存本次 discovery 选中了哪个脚本、命中原因是什么、是来自 `scripts/` 还是 `artifacts/generated/`。

### 12.5 `interfaces.json`

保存接口发现的标准化结果，供 `build_tasks.py` 和复盘使用。

### 12.6 `validation_report.json`

保存抽样校验结果，帮助判断发现脚本是否可继续复用，也为脚本修补提供输入。

### 12.7 `tasks.json`

既是任务快照，也是恢复入口。`resume` 命令建议直接读取它，找出状态不在 `verified` 和 `discarded` 的任务继续执行。

这里建议明确一个实现约束：`tasks.json` 不是“阶段结束后统一落盘”的批处理文件，而是由 `TaskManager` 在任务状态每次发生关键变化时立即刷新。至少包括：

- 任务开始时写入 `running`
- checker 完成后写入 `facts_ready`
- 当前任务全部 scanner 完成后写入 `completed`
- 任务异常时写入 `failed`

### 12.8 `task_facts.jsonl`

每个任务一行，适合边跑边写。推荐字段：

- `task_id`
- `interface_id`
- `checker_version`
- `facts`
- `relevant_files`
- `evidence_refs`
- `created_at`

### 12.9 `findings.raw.jsonl`

保存扫描器原始输出，不做最终裁决。每条记录建议至少保留 `scanner_id`、`findings` 和 `evidence_ids`，便于后续排查误报来源。

### 12.10 `findings.final.jsonl`

保存最终验证后的结论，是对外消费的主结果文件。建议同时保留 `evidence_ids` 和面向人的 `evidence` 摘要，兼顾可追溯性与可读性。

### 12.11 `agent_runs/*`

这一层目录是做 agent 可观测性和效果评估的关键，不建议只保留最终结果文件。每个 attempt 至少包含四类文件：

- `attempt-001.context.json`：记录这次 attempt 启动时注入的角色、facts、`available_evidence`、预加载代码片段、允许工具集合和输出协议。
- `attempt-001.transcript.jsonl`：按事件流记录 `llm_request`、`llm_output`、`tool_call`、`tool_result`、压缩和完成事件，是复盘模型行为的主入口。
- `attempt-001.metrics.json`：汇总 `llm_call_count`、`tool_call_count`、token 消耗、各轮耗时、parse success rate、重试原因、停止原因等指标，方便批量评估。
- `attempt-001.result.json`：保存这次 attempt 解析出的结构化协议结果，成功时是 `ScannerDecision` / `VerifierDecision`，失败时至少记录错误类型、阶段和关联 transcript。

建议把 `metrics.json` 设计成“评估友好”的格式，而不仅是运行时调试信息。例如：

```json
{
  "attempt_id": "attempt-001",
  "role": "scanner",
  "scanner_id": "authorization",
  "model": "gpt-5-mini",
  "status": "completed",
  "llm_call_count": 3,
  "tool_call_count": 5,
  "prompt_tokens": 11240,
  "completion_tokens": 1820,
  "wall_time_ms": 18432,
  "tool_names": ["read_evidence_span", "read_evidence_span", "read_file"],
  "parse_success": true,
  "stop_reason": "completed",
  "transcript_path": "agent_runs/task-001/scanner/attempt-001.transcript.jsonl"
}
```

有了这一层记录，后续就可以系统性回答一些很实际的问题：

- 哪些 scanner 经常进入高 tool 调用但低有效产出的状态
- 哪些 prompt 版本更容易触发 `insufficient_evidence`
- 哪些任务类型会导致 token 异常膨胀
- 哪些误报来自错误证据选择，哪些误报来自模型推理本身

### 12.12 `summary.json`

建议增加一个轻量摘要文件，方便 CLI 和 Web 直接读取：

```json
{
  "scan_id": "scan-20260329-001",
  "project_root": "/path/to/repo",
  "requested_categories": ["authorization", "sqli"],
  "interface_count": 84,
  "task_count": 84,
  "agent_attempt_count": 96,
  "llm_call_count": 244,
  "tool_call_count": 311,
  "scanner_retry_count": 7,
  "insufficient_evidence_count": 9,
  "raw_finding_count": 26,
  "verified_finding_count": 8,
  "started_at": "2026-03-29T00:00:00Z",
  "finished_at": "2026-03-29T00:12:34Z",
  "status": "completed"
}
```

`summary.json` 不替代单次 attempt 的 transcript，但应该提供运行级总览，方便快速观察本次扫描是否出现“LLM 轮数突然升高”“tool 调用异常膨胀”“大量任务落到 `insufficient_evidence`”这类退化信号。

## 13. 状态机、重试与恢复

### 13.1 运行级状态建议

建议把“这次扫描整体进行到哪”和“单个接口任务做到哪”拆成两个状态面管理，而不是只用 `tasks.json` 承担全部恢复语义。

运行级状态建议放在 `run_state.json` 中，至少保留下面这些状态：

- `created`
- `discovering`
- `planning`
- `scanning`
- `aggregating`
- `verifying`
- `completed`
- `failed`
- `partially_completed`

状态流转可以先简化为：

```text
created -> discovering -> planning -> scanning -> aggregating -> verifying -> completed
discovering -> failed -> discovering
scanning -> failed -> scanning
```

这里的关键不是把 phase 切得越细越好，而是让 `resume` 能先判断“应该从哪个大阶段恢复”，再去看任务级状态。

### 13.2 任务状态建议

建议保留下面这些状态：

- `pending`
- `running`
- `facts_ready`
- `completed`
- `aggregated`
- `verified`
- `failed`
- `discarded`

状态流转：

```text
pending -> running -> facts_ready -> completed -> aggregated -> verified
pending -> running -> failed -> pending
completed -> discarded
```

推荐把“何时更新”也写死，避免实现时只在内存里改状态而忘记落盘：

- `pending -> running`：`TaskManager.start_task()` 在开始处理当前任务前立即写回
- `running -> facts_ready`：checker 成功、`task_facts.jsonl` 已落盘后立即写回
- `facts_ready -> completed`：该任务的全部 scanner 或 subagent 顺序执行完后立即写回
- `running/facts_ready -> failed`：当前任务任一步骤抛错后立即写回

双层状态模型里，这两层的职责建议固定为：

- `run_state.json` 负责阶段恢复、全局摘要和最后成功检查点
- `tasks.json` 负责每个接口任务的进度、重试次数和最后错误

### 13.3 事件与检查点建议

仅靠状态字段还不够，恢复逻辑最好再配一个轻量事件流。建议：

- 每次 phase 切换都写一条 `events.jsonl`
- 每次任务开始、facts 就绪、失败、重试、完成都写一条 `events.jsonl`
- 每当某个阶段产物完成且可复用时，更新 `run_state.json.last_successful_checkpoint`

推荐把下面这些文件视为检查点：

- `interfaces.json`
- `validation_report.json`
- `tasks.json`
- `task_facts.jsonl`
- `findings.raw.jsonl`
- `findings.candidates.json`
- `findings.final.jsonl`

这样 `resume` 时就不是“猜哪里做完了”，而是“按 checkpoint 和 event 回放到最近可恢复位置”。

### 13.4 重试规则

建议将重试分层处理：

- 脚本执行失败：由 `runtime/retry.py` 处理命令级重试
- LLM 调用超时：由 `llm_client.py` 处理请求级重试
- 任务级失败：由 `tasks.json` 中的 `retry_count` 控制

推荐上限：

- 命令执行重试 2 次
- LLM 请求重试 2 次
- 任务级重试 1 到 2 次

如果某次失败属于“证据不足”而不是“执行异常”，建议不要盲目重试同一个 prompt，而应优先记录为 `insufficient_evidence`，再决定是否回补 checker 或扩充证据。

### 13.5 `resume` 实现方式

`resume --scan-id <id>` 建议执行下面几步：

1. 先读取 `run_state.json`，确认最近完成的 phase 和 checkpoint
2. 再读取 `tasks.json`，找出 `pending`、`running`、`facts_ready`、`failed` 状态任务
3. 结合 `events.jsonl` 检查最近一次失败点和是否已安排重试
4. 检查对应 `task_facts.jsonl` 和 `findings.raw.jsonl` 是否已存在结果
5. 跳过已完成阶段，只补后续阶段
6. 重写 `summary.json` 和 `run_state.json`

这样可以避免整批任务从头跑。

## 14. 最小伪代码

下面这段伪代码可以作为第一版 `LeadOrchestrator.run_scan()` 的直接参考：

```python
def run_scan(self, request: ScanRequest) -> ScanResult:
    scan_dir = self.artifact_store.create_run_dir(request.scan_id)

    registry = self.registry_loader.load()
    self.validate_categories(request.requested_categories, registry)
    self.artifact_store.write_json(scan_dir / "scanner_registry.json", registry)

    architecture = self.architecture_analyzer.analyze(request.project_root)
    self.artifact_store.write_json(
        scan_dir / "architecture_profile.json",
        architecture,
    )

    script_match = self.discovery_service.resolve_script(
        project_root=request.project_root,
        architecture=architecture,
        scan_dir=scan_dir,
    )
    self.artifact_store.write_json(
        scan_dir / "script_match.json",
        script_match,
    )

    interfaces = self.discovery_service.run(
        script_path=script_match.path,
        project_root=request.project_root,
        scan_dir=scan_dir,
    )
    self.artifact_store.write_json(scan_dir / "interfaces.json", interfaces)

    validation = self.discovery_validator.validate(
        project_root=request.project_root,
        architecture=architecture,
        interfaces=interfaces,
        scan_dir=scan_dir,
    )
    self.artifact_store.write_json(
        scan_dir / "validation_report.json",
        validation,
    )

    if validation.needs_regeneration:
        script_match = self.discovery_service.repair_or_generate(
            project_root=request.project_root,
            architecture=architecture,
            validation=validation,
            scan_dir=scan_dir,
        )
        self.artifact_store.write_json(
            scan_dir / "script_match.json",
            script_match,
        )
        interfaces = self.discovery_service.run(
            script_path=script_match.path,
            project_root=request.project_root,
            scan_dir=scan_dir,
        )
        self.artifact_store.write_json(scan_dir / "interfaces.json", interfaces)
        validation = self.discovery_validator.validate(
            project_root=request.project_root,
            architecture=architecture,
            interfaces=interfaces,
            scan_dir=scan_dir,
        )
        self.artifact_store.write_json(
            scan_dir / "validation_report.json",
            validation,
        )
        if validation.needs_regeneration:
            raise DiscoveryValidationError("discovery script still mismatches sampled source files")

    tasks = self.task_builder.build(
        scan_id=request.scan_id,
        interfaces=interfaces,
        requested_categories=request.requested_categories,
    )
    self.task_manager.initialize(scan_dir=scan_dir, tasks=tasks)

    raw_findings = []
    for task in self.task_manager.iter_runnable_tasks():
        scanners = self.resolve_scanners(task, registry)
        self.task_manager.start_task(
            task_id=task.task_id,
            scanner_ids=[scanner.scanner_id for scanner in scanners],
        )
        try:
            facts = self.checker_runner.run_for_task(task, request.project_root)
            self.artifact_store.append_jsonl(scan_dir / "task_facts.jsonl", facts)
            self.task_manager.mark_facts_ready(task.task_id)

            for scanner in scanners:
                finding = self.scanner_executor.run(
                    task=task,
                    facts=facts,
                    scanner=scanner,
                )
                raw_findings.append(finding)
                self.artifact_store.append_jsonl(
                    scan_dir / "findings.raw.jsonl",
                    finding,
                )
                self.task_manager.mark_scanner_finished(
                    task_id=task.task_id,
                    scanner_id=scanner.scanner_id,
                )

            self.task_manager.mark_task_completed(task.task_id)
        except Exception as exc:
            self.task_manager.mark_task_failed(task.task_id, exc)
            raise

    candidates = self.finding_aggregator.aggregate(raw_findings)
    self.artifact_store.write_json(
        scan_dir / "findings.candidates.json",
        candidates,
    )

    verified = self.verifier_executor.run(candidates)
    for item in verified:
        self.artifact_store.append_jsonl(
            scan_dir / "findings.final.jsonl",
            item,
        )

    return ScanResult(scan_id=request.scan_id, findings=verified)
```

技术要点：

- `LeadOrchestrator` 负责推进阶段，不把主流程退化成一个通用 tool loop。
- `TaskManager` 负责任务级状态推进，并在每个任务完成后立刻把结果刷回 `tasks.json` 和 `events.jsonl`。
- `checker_runner.run_for_task()` 是 Python 事实提取和 Agent 语义判断之间的关键枢纽。
- `for task in self.task_manager.iter_runnable_tasks()` 再套 `for scanner in scanners` 的结构，就是这里的 `run_subagent` 执行语义。
- 每个阶段都及时落盘，是后续 `resume`、局部重跑和误报复盘的前提。

## 15. 第一版建议优先实现的文件

如果目标是尽快跑通最小闭环，建议优先顺序如下：

1. `src/code_scan_agent/models/*.py`
2. `src/code_scan_agent/storage/artifact_store.py`
3. `src/code_scan_agent/storage/jsonl_writer.py`
4. `src/code_scan_agent/architecture/analyzer.py`
5. `src/code_scan_agent/registry/loader.py`
6. `src/code_scan_agent/discovery/reuse.py`
7. `scripts/discover_interfaces.py`
8. `src/code_scan_agent/discovery/runner.py`
9. `src/code_scan_agent/discovery/validator.py`
10. `scripts/build_tasks.py`
11. `src/code_scan_agent/planning/task_builder.py`
12. `src/code_scan_agent/checkers/base.py`
13. `src/code_scan_agent/agents/scanner_executor.py`
14. `src/code_scan_agent/aggregation/merger.py`
15. `src/code_scan_agent/agents/verifier_executor.py`
16. `src/code_scan_agent/orchestrator/task_manager.py`
17. `src/code_scan_agent/orchestrator/lead.py`
18. `src/code_scan_agent/cli.py`

测试建议同步补上：

- `tests/unit/test_architecture_analyzer.py`
- `tests/unit/test_registry_loader.py`
- `tests/unit/test_discovery_validator.py`
- `tests/unit/test_task_builder.py`
- `tests/unit/test_task_manager.py`
- `tests/unit/test_merger.py`
- `tests/integration/test_scan_pipeline.py`

## 16. 设计优点与局限

### 优点

- 主流程是显式状态机，调试、恢复和复盘路径都比纯 Agent 编排更清晰。
- 证据目录和证据正文分离，既保留可追溯性，又避免上下文失控。
- discovery 被放进“识别架构 -> 运行脚本 -> 抽样校验 -> 必要时修补”的闭环里，后续阶段更稳。
- 固定 tool profile 能把权限边界、失败行为和 prompt 设计一起稳定下来。

### 局限

- discovery 的正确性仍然强依赖 `ArchitectureAnalyzer` 和 `DiscoveryValidator` 的规则质量。
- checker 的证据链如果不够好，scanner 和 verifier 的上限也会被一起拉低。
- 多语言、多框架项目的调用链和 AST 支持很难一次做全，第一版需要接受分阶段覆盖。
- 本文默认的是单机、单工作区、单次扫描实现，不覆盖生产级沙箱和分布式调度。
- 如果后续 scanner 数量增多，吞吐瓶颈可能会先出现在任务级 LLM 成本和验证阶段。

## 17. 小结

如果说 [code-scan-agent-architecture.md](./code-scan-agent-architecture.md) 解决的是“为什么这样分层”，[code-scan-project-overview.md](./code-scan-project-overview.md) 解决的是“项目应该长什么样”，那么本文解决的是“第一版代码应该怎么写、对象怎么传、工具怎么定、文件怎么落”。

最关键的落地点只有三条：

- 先稳定 `ArchitectureProfile`、`ValidationReport` 这类发现链路契约，再扩展 scanner 数量。
- 先稳定 Python 执行层，再增加 Agent 智能度。
- 先固定 `tools` action space，再优化 prompt 和并发策略。

按这个顺序推进，项目更容易在第一版就跑起来，也更容易在后续演进时保持可控。
