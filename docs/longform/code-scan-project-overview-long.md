# code-scan-agent 项目总览

> 这是 `docs/longform/` 下的长文参考文件，仅供人类补查细节，不供 agent 直接整篇读取。agent 必须先从入口页开始，只能按需局部查阅本文件。

这篇文档保留“项目骨架”和“代码目录映射”的视角，适合先建立整体心智模型，再决定是否进入架构、Discovery 或实现专题。

返回：[文档导航](./README.md) | [架构入口](./code-scan-agent-architecture.md) | [Discovery 入口](./code-scan-discovery-framework-analysis.md) | [实现入口](./code-scan-implementation-details.md)

## 建议怎么读

- 只想先看项目长什么样：继续读这篇。
- 想看多 Agent 分层原因：跳到 [`code-scan-agent-architecture.md`](./code-scan-agent-architecture.md)。
- 想看 Discovery 机制：跳到 [`code-scan-discovery-framework-analysis.md`](./code-scan-discovery-framework-analysis.md)。
- 想看代码与产物契约：跳到 [`code-scan-implementation-details.md`](./code-scan-implementation-details.md)。
- 想直接跑测试：跳到 [`testing/README.md`](./testing/README.md)。

## 1. 可执行项目架构

前面的章节已经说明了职责分层、数据流和执行策略。为了把这套设计真正做成一个能运行、能调试、能持续演进的项目，第一版采用一个“Python 工程骨架 + 脚本执行层 + Agent 适配层 + 结果存储层”的实现结构。

### 1.1 推荐项目目录

```text
code-scan-agent/
├── pyproject.toml
├── README.md
├── configs/
│   └── settings.example.yaml
├── prompts/
│   ├── script_planner.md
│   ├── verifier.md
│   └── scanners/
│       ├── authorization.md
│       ├── sqli.md
│       └── ...
├── scripts/
│   ├── discover_interfaces.py
│   ├── build_tasks.py
│   └── run_checker.py
├── src/code_scan_agent/
│   ├── cli.py
│   ├── app.py
│   ├── config.py
│   ├── architecture/
│   │   └── analyzer.py
│   ├── models/
│   │   ├── interface.py
│   │   ├── task.py
│   │   ├── facts.py
│   │   ├── finding.py
│   │   ├── discovery.py
│   │   ├── runtime.py
│   │   └── verdict.py
│   ├── orchestrator/
│   │   ├── lead.py
│   │   └── task_manager.py
│   ├── registry/
│   │   ├── loader.py
│   │   └── schemas.py
│   ├── discovery/
│   │   ├── reuse.py
│   │   ├── generator.py
│   │   ├── runner.py
│   │   └── validator.py
│   ├── planning/
│   │   └── task_builder.py
│   ├── checkers/
│   │   ├── base.py
│   │   ├── auth_checker.py
│   │   ├── input_checker.py
│   │   ├── sink_checker.py
│   │   └── callgraph.py
│   ├── agents/
│   │   ├── llm_client.py
│   │   ├── scanner_executor.py
│   │   ├── verifier_executor.py
│   │   └── isolation.py
│   ├── aggregation/
│   │   ├── merger.py
│   │   ├── deduper.py
│   │   └── ranker.py
│   ├── storage/
│   │   ├── artifact_store.py
│   │   └── jsonl_writer.py
│   └── runtime/
│       ├── command.py
│       ├── workspace.py
│       └── retry.py
├── artifacts/
│   ├── generated/
│   └── runs/
│       └── <scan_id>/
└── tests/
    ├── unit/
    ├── integration/
    └── fixtures/
```

这个目录结构的核心思想是：

- `scripts/` 放稳定、可单独执行的 Python 扫描脚本。
- `src/code_scan_agent/` 放主程序和编排逻辑。
- `prompts/` 放 Agent 提示模板，其中 `prompts/scanners/*.md` 同时承担 scanner 定义和 prompt 正文。
- `configs/settings.example.yaml` 只保留模型、并发度、超时等全局运行参数，不再把目录路径和 discovery 策略做成配置项。
- `artifacts/runs/<scan_id>/` 作为约定的默认运行目录，放每次扫描的全部中间产物和最终结果，保证可追溯。
- `artifacts/generated/` 作为约定的临时脚本目录，存放由 Agent 补齐生成的 Python 脚本。

### 1.2 核心模块职责

建议把项目分成下面几类模块：

- `cli.py`
  - 提供命令行入口，例如 `scan`、`resume`、`verify`。
  - 负责解析用户输入、`scan_id` 和扫描类别。

- `app.py`
  - 作为应用启动器，组装全局运行参数、注册表、存储层和主编排器。
  - 适合给 CLI、HTTP API、CI Job 复用。

- `orchestrator/lead.py` 与 `orchestrator/task_manager.py`
  - `lead.py` 负责驱动完整流程，但不直接承担接口提取、事实分析和结果落盘细节。
  - `task_manager.py` 负责维护任务状态快照、失败记录和恢复入口。

- `architecture/`
  - 在脚本匹配前识别仓库语言、框架、路由风格和入口分布。
  - 产出 `ArchitectureProfile` 供 discovery 复用、生成和复盘使用。

- `registry/`
  - 扫描 `prompts/scanners/*.md`，解析 scanner frontmatter。
  - 校验用户要求的漏洞类别是否已注册。
  - 解析扫描类别和提示模板的映射关系。

- `discovery/`
  - 按约定路径优先查找可复用的 Python 接口发现脚本。
  - 找不到时再调用脚本生成 Agent 补齐新的 Python 脚本。
  - 执行脚本并把结果标准化成统一 `interface` 结构。
  - 对 `interfaces.json` 做抽样校验，必要时驱动脚本修补或重生成。

- `planning/`
  - 把 `interfaces.json` 转换成 `tasks.json`。
  - 补齐 `task_id`、状态、重试计数和绑定扫描类别。

- `checkers/`
  - 负责真正的事实提取。
  - 输出当前接口的参数来源、鉴权线索、危险 API、数据流节点和相关文件片段。

- `agents/`
  - 负责和模型交互。
  - 按扫描器类型加载对应 scanner markdown 正文。
  - 保证每个任务在独立上下文里执行。

- `aggregation/`
  - 对多个扫描器返回的结果做去重、归并和风险排序。
  - 为验证 Agent 生成更紧凑的候选输入。

- `storage/`
  - 管理扫描运行目录。
  - 统一写入 `interfaces.json`、`tasks.json`、`task_facts.jsonl`、`findings.raw.jsonl`、`findings.final.jsonl`。

- `runtime/`
  - 封装脚本执行、超时、重试、工作目录切换和命令日志。
  - 保证 Python 执行层和 Agent 层之间的边界清晰。

### 1.3 关键对象与文件契约

除了运行时对象，scanner 本身也采用类似 Claude Code subagent 的单文件定义方式：文件头放 frontmatter，正文放完整提示词。

例如：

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

推荐约定如下：

- 文件路径使用 `prompts/scanners/<scanner_id>.md`
- `scanner_id` 默认使用文件名，例如 `authorization`
- frontmatter 最小只保留 `name` 和 `description`
- markdown 正文就是该 scanner 的 system prompt
- `registry/loader.py` 只解析 frontmatter 生成“可用 scanner 列表”
- `scanner_executor.py` 真正执行时再加载正文内容

为了让项目真正可执行，第一版需要先把下面这些对象定义成稳定的数据模型和运行协议：

- `InterfaceRecord`
  - 对应接口发现结果。
  - 字段至少包含 `interface_id`、`method`、`path`、`file_path`、`line`、`framework`。

- `ScanTask`
  - 对应待执行任务。
  - 字段至少包含 `task_id`、`interface_id`、`requested_categories`、`status`、`retry_count`。

- `TaskFacts`
  - 对应 Python 检查器输出。
  - 字段至少包含 `task_id`、`facts`、`relevant_files`、`checker_version`。

- `RawFinding`
  - 对应单个扫描 Agent 的原始分析结果。
  - 字段至少包含 `task_id`、`scanner_id`、`based_on_facts`、`findings`。

- `VerifiedFinding`
  - 对应验证 Agent 输出的最终结论。
  - 字段至少包含 `interface_id`、`category`、`verdict`、`final_severity`、`confidence`、`recommendation`。

- `ScannerDefinition`、`ScanRequest`、`ArchitectureProfile`、`ScriptCapability`、`ValidationReport`
  - 负责稳定注册表输入、架构画像、脚本能力声明和 discovery 校验闭环。

- `EvidenceRef`
  - 负责把 checker 输出固定成“证据目录”而不是源码正文。
  - `available_evidence` 只暴露索引信息，正文统一通过 `read_evidence_span(evidence_id)` 按需读取。

- `ScanRunState`、`ScanEvent`、`TaskFailureRecord`
  - 负责运行级检查点、事件流和失败恢复。
  - `resume` 首先依赖这些对象判断从哪个阶段、哪个任务继续。

- `ScannerDecision`、`VerifierDecision`、`RepairResult`
  - 负责约束 scanner、verifier 和脚本修补环节的结构化输出。
  - 这些协议字段是聚合、验证和复盘的固定输入，不能退化成自由文本。

如果这些对象和协议先稳定下来，后续无论是替换 LLM、增加扫描器、引入并发池，还是接入 Web 界面，都不会破坏主流程。

### 1.4 推荐运行入口

第一版建议只提供 CLI 入口，不急着先做 Web 界面。

建议把全局运行参数和本次扫描输入分开管理，并遵循“约定大于配置”：

- `configs/settings.example.yaml` 负责保存模型配置、并发度、默认超时等全局参数。
- 运行目录默认固定为 `artifacts/runs/<scan_id>/`，生成脚本默认固定写入 `artifacts/generated/`，通常不需要单独配置。
- CLI 参数负责保存本次扫描的 `project_root`、`categories`、`scan_id` 等运行时输入。

scanner 专属说明、触发条件和描述不再放单独配置文件，而是放进 `prompts/scanners/*.md` 的 frontmatter 与正文中。

最小命令可以设计为：

```bash
python -m code_scan_agent.cli scan \
  --project-root /path/to/repo \
  --categories authorization,sqli
```

推荐再补两个辅助命令：

```bash
python -m code_scan_agent.cli resume --scan-id scan-20260329-001
python -m code_scan_agent.cli verify --scan-id scan-20260329-001
```

其中：

- `scan` 用于完整执行从接口发现到最终落盘的主流程。
- `resume` 用于失败任务恢复，避免整批任务从头跑。
- `verify` 用于只重跑聚合与验证阶段，适合 prompt 调整后的复核。
- 如果用户不显式指定 `scan_id`，系统可以按约定自动生成，并把结果写入 `artifacts/runs/<scan_id>/`。

### 1.5 主执行链路如何映射到代码

建议把端到端流程落实成下面这条调用链：

```text
CLI
  -> App
  -> LeadOrchestrator
  -> ArchitectureAnalyzer
  -> ScannerRegistryLoader
  -> DiscoveryReuse / DiscoveryGenerator / DiscoveryRunner
  -> DiscoveryValidator
  -> TaskBuilder
  -> TaskManager
  -> CheckerRunner
  -> ScannerExecutor
  -> FindingAggregator
  -> VerifierExecutor
  -> ArtifactStore / JsonlWriter
```

这条链路和前文的数据流是一一对应的，只是把抽象的 Agent 分工进一步落成了工程模块。建议每一层只接受结构化对象，不直接传递未约束的自然语言文本。

### 1.6 一次扫描的最小执行顺序

如果按这个项目架构实现，一次扫描在代码中的执行顺序建议固定为：

1. `cli.py` 解析输入参数并创建 `scan_id`，统一组装为 `ScanRequest`。
2. `app.py` 加载全局配置、扫描器注册表和运行时依赖。
3. `orchestrator/lead.py` 校验用户要求的扫描类别，并初始化 `ScanRunState`。
4. `architecture/analyzer.py` 先产出 `architecture_profile.json`，为脚本匹配和后续复盘提供统一画像。
5. `discovery/reuse.py` 按约定路径搜索是否存在可复用的 Python 接口发现脚本，例如 `scripts/discover_interfaces.py`。
6. 如果不存在或能力不匹配，则由 `discovery/generator.py` 调用脚本生成 Agent 补齐脚本，并默认写入 `artifacts/generated/`。
7. `discovery/runner.py` 执行脚本并写出 `interfaces.json`。
8. `discovery/validator.py` 对接口结果做抽样校验；如果 `ValidationReport.needs_regeneration=True`，则回到脚本修补或重生成阶段。
9. `planning/task_builder.py` 生成 `tasks.json`，并由 `orchestrator/task_manager.py` 维护任务状态快照。
10. `checkers/` 为每个任务提取事实、生成 `EvidenceRef`，并写入 `task_facts.jsonl`。
11. `agents/scanner_executor.py` 按任务和扫描器组合启动隔离扫描，输出 `ScannerDecision` 协议结果。
12. `aggregation/` 合并原始发现并生成待验证候选集合。
13. `agents/verifier_executor.py` 输出 `VerifierDecision` 协议结果。
14. `storage/` 将最终结果写入 `findings.final.jsonl`、运行摘要和恢复所需的状态产物。

这样一来，就算某一层暂时还不够智能，系统依然可以运行，因为每一步都有显式输入和显式输出。

### 1.7 第一版建议优先实现的文件

如果按最小可用版本推进，建议优先把下面这些文件做出来：

- `src/code_scan_agent/cli.py`
- `src/code_scan_agent/orchestrator/lead.py`
- `src/code_scan_agent/orchestrator/task_manager.py`
- `src/code_scan_agent/architecture/analyzer.py`
- `src/code_scan_agent/registry/loader.py`
- `src/code_scan_agent/discovery/runner.py`
- `src/code_scan_agent/discovery/validator.py`
- `src/code_scan_agent/planning/task_builder.py`
- `src/code_scan_agent/checkers/base.py`
- `src/code_scan_agent/agents/scanner_executor.py`
- `src/code_scan_agent/agents/verifier_executor.py`
- `src/code_scan_agent/aggregation/merger.py`
- `src/code_scan_agent/storage/jsonl_writer.py`
- `scripts/discover_interfaces.py`
- `scripts/build_tasks.py`
- `prompts/scanners/authorization.md`

这些文件一旦齐备，就已经足够跑通“接口发现 -> 任务生成 -> 单类漏洞扫描 -> 结果验证 -> JSONL 落盘”的最小闭环。
