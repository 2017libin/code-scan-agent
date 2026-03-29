# Code Scan v1 Spec

## 1. 文档目的

这份 spec 用来把 [code-scan-implementation-details.md](../code-scan-implementation-details.md) 转成当前仓库里的可执行落地计划，并作为后续实现阶段的唯一进度记录入口。

本文同时承担三件事：

- 锁定 `code-scan` 第一版的范围、边界和验收标准。
- 约束当前仓库里的目标目录、关键数据契约和实现顺序。
- 记录执行状态、关键决策和阶段性结果，避免计划散落在对话中。

## 2. 文档元信息

| 字段 | 值 |
|---|---|
| 项目名 | `code-scan` |
| 版本目标 | `v1` |
| 当前状态 | `done` |
| 最后更新 | `2026-03-29` |
| 当前负责人 | `Codex` |
| 主要依据 | `code-scan-agent/docs/code-scan-implementation-details.md` |
| 补充依据 | `code-scan-agent/docs/code-scan-project-overview.md` |

## 3. 当前仓库适配决策

第一版项目代码集中放在当前仓库下的 `code-scan-agent/` 子目录，采用下面的目标布局：

```text
.
└── code-scan-agent/
    ├── pyproject.toml
    ├── docs/
    │   ├── code-scan-agent-architecture.md
    │   ├── code-scan-project-overview.md
    │   ├── code-scan-implementation-details.md
    │   └── specs/
    │       ├── code-scan-v1-spec.md
    │       └── code-scan-openai-only-provider-spec.md
    ├── configs/
    ├── prompts/
    ├── scripts/
    ├── artifacts/
    ├── src/
    │   └── code_scan_agent/
    └── tests/
        ├── unit/
        ├── integration/
        └── fixtures/
```

本次实现明确采用以下仓库级决策：

- 项目实现集中放在 `code-scan-agent/` 子目录，避免与当前仓库其他内容混放。
- 运行产物固定写入 `code-scan-agent/artifacts/runs/<scan_id>/`。
- Agent 生成或修补的临时脚本固定写入 `code-scan-agent/artifacts/generated/`。
- 第一版的可运行演示以 `code-scan-agent/tests/fixtures/` 下的示例 API 项目为主，不要求当前仓库本身就是被扫描目标。
- 第一版必须提供一个离线可跑通的 `mock` LLM provider；真实模型接入作为可选能力保留。

## 4. 范围定义

### 4.1 v1 必须实现

- 可运行 CLI：
  - `scan`
  - `resume`
  - `verify`
- Python-first 主流程：
  - 架构识别
  - discovery 脚本选择/执行
  - 抽样校验
  - 任务生成
  - checker 事实提取
  - scanner 扫描
  - verifier 裁决
  - artifact 落盘
- 固定目录和 artifact 契约：
  - `scanner_registry.json`
  - `architecture_profile.json`
  - `script_match.json`
  - `interfaces.json`
  - `validation_report.json`
  - `tasks.json`
  - `task_facts.jsonl`
  - `findings.raw.jsonl`
  - `findings.candidates.json`
  - `findings.final.jsonl`
  - `run_state.json`
  - `events.jsonl`
  - `summary.json`
- 最小扫描类别：`authorization`
- 最小 scanner 数量：`1`
- 最小 verifier：`1`
- 最小架构支持：
  - Python
  - FastAPI
  - Flask
  - 通用 decorator/route pattern fallback
- 最小恢复能力：
  - 基于 `run_state.json` 判断阶段恢复点
  - 基于 `tasks.json` 恢复未完成任务
  - `verify` 可单独重跑候选裁决阶段

### 4.2 v1 明确不做

- 多语言完整覆盖
- 多工作区/多租户/分布式调度
- Web UI
- 让 Agent 直接修改被扫描仓库的业务源码
- 动态 tool profile 组装
- 高并发任务池优化
- 多 scanner 协同复杂路由

## 5. 关键实现约束

### 5.1 架构原则

- 主流程中心必须是 `LeadOrchestrator`，不是 Lead Agent。
- `TaskManager` 必须在任务状态变化时即时刷新 `tasks.json`。
- Scanner 和 Verifier 只能通过固定 role tool profile 访问上下文。
- 证据目录和证据正文必须分离。
- 每个关键阶段都必须有可复用 artifact。

### 5.2 运行约束

- 默认顺序执行，先不把并发作为 v1 阻塞项。
- 默认 provider 为 `mock`，保证无 API key 时也能跑完整闭环。
- 真实模型适配先保留 `anthropic` 入口，但不作为集成测试前置条件。
- 除 `scripts/`、`artifacts/generated/`、运行目录外，工具层不开放写权限。

### 5.3 状态约束

- 运行级 phase 至少包含：
  - `created`
  - `discovering`
  - `planning`
  - `scanning`
  - `aggregating`
  - `verifying`
  - `completed`
  - `failed`
- 任务级 status 至少包含：
  - `pending`
  - `running`
  - `facts_ready`
  - `completed`
  - `failed`
  - `verified`
  - `discarded`

## 6. MVP 交付物

### 6.1 代码结构

- `code-scan-agent/pyproject.toml`
- `code-scan-agent/configs/settings.example.yaml`
- `code-scan-agent/prompts/scanners/authorization.md`
- `code-scan-agent/scripts/discover_interfaces.py`
- `code-scan-agent/src/code_scan_agent/cli.py`
- `code-scan-agent/src/code_scan_agent/app.py`
- `code-scan-agent/src/code_scan_agent/config.py`
- `code-scan-agent/src/code_scan_agent/models/*.py`
- `code-scan-agent/src/code_scan_agent/storage/*.py`
- `code-scan-agent/src/code_scan_agent/architecture/analyzer.py`
- `code-scan-agent/src/code_scan_agent/registry/loader.py`
- `code-scan-agent/src/code_scan_agent/discovery/*.py`
- `code-scan-agent/src/code_scan_agent/planning/task_builder.py`
- `code-scan-agent/src/code_scan_agent/checkers/*.py`
- `code-scan-agent/src/code_scan_agent/agents/*.py`
- `code-scan-agent/src/code_scan_agent/aggregation/*.py`
- `code-scan-agent/src/code_scan_agent/orchestrator/*.py`
- `code-scan-agent/tests/unit/*.py`
- `code-scan-agent/tests/integration/test_scan_pipeline.py`
- `code-scan-agent/tests/fixtures/apps/*`

### 6.2 可运行命令

以下命令应在 v1 完成时可执行：

```bash
cd code-scan-agent
python -m code_scan_agent.cli scan \
  --project-root tests/fixtures/apps/fastapi_auth_demo \
  --categories authorization \
  --scan-id demo-fastapi-auth
```

```bash
cd code-scan-agent
python -m code_scan_agent.cli resume --scan-id demo-fastapi-auth
```

```bash
cd code-scan-agent
python -m code_scan_agent.cli verify --scan-id demo-fastapi-auth
```

### 6.3 验收标准

- `scan` 能生成完整 artifact 链，不因缺少外部模型而阻塞。
- `summary.json` 能输出总任务数、完成数、候选数、最终确认数、失败数。
- `tasks.json` 在单任务完成后即时可见状态变化。
- `resume` 能跳过已完成阶段和任务，仅补剩余部分。
- `verify` 能基于现有候选结果重写 `findings.final.jsonl`。
- 至少一套集成测试可验证从 discovery 到 final finding 的完整闭环。

### 6.4 当前验证方式

截至 `2026-03-29`，当前仓库建议优先通过 Conda 环境验证，避免系统 Python 缺少 `pytest`、`pydantic`、`PyYAML` 等依赖导致结果不稳定。

如果 `conda` 不在 `PATH` 中，当前机器可直接使用：

```bash
/home/lb/miniconda3/bin/conda
```

推荐验证步骤如下：

```bash
/home/lb/miniconda3/bin/conda create -n code-scan-agent python=3.11 -y
```

```bash
/home/lb/miniconda3/bin/conda run -n code-scan-agent \
  python -m pip install -e /home/lb/source/learn-claude-code/code-scan-agent \
  pytest \
  pydantic
```

```bash
/home/lb/miniconda3/bin/conda run -n code-scan-agent \
  python -m unittest discover -s /home/lb/source/learn-claude-code/code-scan-agent/tests/unit -q
```

```bash
/home/lb/miniconda3/bin/conda run -n code-scan-agent \
  python -m pytest /home/lb/source/learn-claude-code/code-scan-agent/tests/unit -q --capture=no
```

说明：

- 第一条 `unittest` 命令用于验证当前单元测试在最小标准库入口下可通过。
- 第二条 `pytest` 命令用于验证 `pyproject.toml` 中声明的开发测试依赖可正常工作。
- 在当前机器上，直接使用 `conda run ... pytest -q` 会触发输出捕获相关的 `FileNotFoundError`；改为 `python -m pytest -q --capture=no` 后已验证通过。
- 若需交互式切换环境，可先执行 `source /home/lb/miniconda3/etc/profile.d/conda.sh`，再执行 `conda activate code-scan-agent`。

## 7. 数据契约基线

第一版必须先稳定以下对象：

- `ScanRequest`
- `ScannerDefinition`
- `ArchitectureProfile`
- `ScriptCapability`
- `ValidationReport`
- `InterfaceRecord`
- `ScanTask`
- `TaskFacts`
- `EvidenceRef`
- `RawFinding`
- `CandidateFinding`
- `VerifiedFinding`
- `ScanRunState`
- `ScanEvent`
- `ScannerDecision`
- `VerifierDecision`
- `RepairResult`
- `TaskFailureRecord`
- `AgentRunRecord`

这些对象优先用 `pydantic` 实现，要求：

- 支持稳定 JSON 序列化。
- 字段命名与文档约定一致。
- 能直接作为 artifact 的读写契约。

## 8. 分阶段实现计划

| 阶段 | 名称 | 目标 | 状态 |
|---|---|---|---|
| P0 | Spec 定稿 | 锁定范围、结构、验收与任务板 | `done` |
| P1 | 工程骨架 | 建立 `pyproject.toml`、包结构、配置与基础入口 | `done` |
| P2 | 模型与存储 | 实现核心模型、`ArtifactStore`、JSON/JSONL 写入器 | `done` |
| P3 | 架构与发现 | 实现 `ArchitectureAnalyzer`、脚本匹配、discovery 运行与校验 | `done` |
| P4 | 任务与检查器 | 实现 `TaskBuilder`、`TaskManager`、最小 `auth_checker`/`callgraph` | `done` |
| P5 | Agent 执行链 | 实现 registry、mock/anthropic provider、scanner/verifier executor | `done` |
| P6 | 主编排与 CLI | 接通 `LeadOrchestrator`、`scan/resume/verify` | `done` |
| P7 | 测试与示例 | 单元测试、集成测试、fixture app、README 补充 | `done` |

## 9. 任务板

| ID | 任务 | 依赖 | 状态 | 备注 |
|---|---|---|---|---|
| T00 | 生成并提交本 spec | 无 | `done` | 本文件 |
| T01 | 初始化 `pyproject.toml` 与 `src/code_scan_agent` 包结构 | T00 | `done` | 已在 `code-scan-agent/` 下建立 `src` layout、基础子包与目录骨架，采用 Python 3.11+ |
| T02 | 补齐 `config.py`、`app.py`、`settings.example.yaml` | T01 | `done` | 已在 `code-scan-agent/` 下接通默认 provider=`mock` 的最小装配与 CLI 入口 |
| T03 | 实现核心 `models` 与序列化约束 | T01 | `done` | 已补齐 `models/*` 数据契约、嵌套序列化/反序列化基类与运行态摘要对象；当前环境缺少 `pydantic`，先以标准库强类型实现保持可运行 |
| T04 | 实现 `storage/artifact_store.py` 与 JSONL writer | T03 | `done` | 已支持运行目录创建、JSON/JSONL 落盘与基础 artifact bootstrap |
| T05 | 实现 `architecture/analyzer.py` | T02 | `done` | 已支持 Python/FastAPI/Flask、OpenAPI 线索与 decorator route fallback 的静态画像输出 |
| T06 | 实现 `discovery/reuse.py`、`runner.py`、`validator.py` | T04,T05 | `done` | 已接通内置脚本匹配、执行、抽样校验与 `script_match.json` / `interfaces.json` / `validation_report.json` 闭环 |
| T07 | 实现 `scripts/discover_interfaces.py` | T05 | `done` | 已新增可离线执行的内置 Python discovery 脚本及 `.meta.json` 能力声明 |
| T08 | 实现 `planning/task_builder.py` 与 `orchestrator/task_manager.py` | T03,T04,T06 | `done` | 已接通任务生成、`tasks.json` 即时刷新与 `events.jsonl` 任务事件 |
| T09 | 实现最小 checker pipeline | T03,T08 | `done` | 已新增 `callgraph` / `auth_checker` 与 `task_facts.jsonl` 事实闭环 |
| T10 | 实现 scanner registry 与 `prompts/scanners/authorization.md` | T01 | `done` | 已新增 `prompts/scanners/authorization.md`，`registry/loader.py` 现会校验 frontmatter 和 prompt body 最小契约 |
| T11 | 实现 mock scanner/verifier executor | T03,T09,T10 | `done` | 已新增离线 `MockDecisionProvider`、`ScannerExecutor`、`VerifierExecutor`，保证无外部模型时仍可完成扫描与验证 |
| T12 | 实现 `aggregation` 与 final finding 输出 | T11 | `done` | 已新增 `aggregation/merger.py`，接通 `findings.raw.jsonl -> findings.candidates.json -> findings.final.jsonl` 闭环 |
| T13 | 实现 `LeadOrchestrator` 与 CLI 三个命令 | T04,T06,T08,T12 | `done` | `scan` 现可跑到 `completed`；`resume` 可复用已完成阶段；`verify` 可基于候选结果重写最终发现 |
| T14 | 构建 fixture app 与集成测试 | T07,T11,T13 | `done` | 已补齐 FastAPI fixture、真实 CLI 集成测试与 README 验证说明 |
| T15 | 接入可选 `anthropic` provider | T11,T13 | `done` | 已接通真实 `anthropic` provider；当缺少 `anthropic` 依赖或 `api_key/ANTHROPIC_API_KEY` 时自动回落到 mock，保持离线闭环 |

## 10. Artifact 验收清单

| 文件 | 作用 | MVP 要求 |
|---|---|---|
| `scanner_registry.json` | 已注册 scanner 快照 | 必须 |
| `architecture_profile.json` | 架构识别结果 | 必须 |
| `script_match.json` | discovery 脚本选择结果 | 必须 |
| `interfaces.json` | 接口清单 | 必须 |
| `validation_report.json` | discovery 抽样校验结果 | 必须 |
| `tasks.json` | 任务快照与恢复入口 | 必须 |
| `task_facts.jsonl` | checker 输出事实 | 必须 |
| `findings.raw.jsonl` | scanner 原始输出 | 必须 |
| `findings.candidates.json` | 聚合候选 | 必须 |
| `findings.final.jsonl` | verifier 最终输出 | 必须 |
| `run_state.json` | 运行级检查点 | 必须 |
| `events.jsonl` | 关键事件流 | 必须 |
| `summary.json` | 运行摘要 | 必须 |

## 11. 风险与缓解

| 风险 | 影响 | 缓解策略 |
|---|---|---|
| 当前环境没有可用 LLM 凭证 | 主流程不可运行 | `mock` provider 作为默认路径 |
| 当前仓库不是 Web API 项目 | 无法直接证明扫描闭环 | 增加 `code-scan-agent/tests/fixtures/apps/` 示例项目 |
| discovery 规则不稳定 | 下游任务全受影响 | 先缩到 Python/FastAPI/Flask，并保留 `validation_report.json` 闭环 |
| scope 过大 | 实现拖慢，无法交付 | v1 只做 `authorization` 一类 |
| 恢复逻辑复杂 | `resume` 不可靠 | 强制 `run_state.json + tasks.json + events.jsonl` 三层恢复依据 |

## 12. 决策记录

| 日期 | 决策 |
|---|---|
| 2026-03-29 | 项目代码最终统一放入当前仓库下的 `code-scan-agent/` 子目录，避免与仓库其他内容混放。 |
| 2026-03-29 | v1 范围收敛为 `authorization` 单扫描类别。 |
| 2026-03-29 | 默认提供 `mock` LLM provider，保证离线可运行。 |
| 2026-03-29 | 演示和集成测试目标使用 `code-scan-agent/tests/fixtures/apps/` 下的样例项目。 |
| 2026-03-29 | v1 在未接通真实在线 provider 前，`anthropic/dashscope/openai` 等本地配置先回落到 mock 执行链，保证 CLI 和 artifact 闭环的离线可用性。 |
| 2026-03-29 | `anthropic` provider 已升级为可选真实在线实现；若缺少依赖或凭证，则继续自动回落到 `mock`，`dashscope/openai` 暂仍保持 fallback。 |

## 13. 执行日志

| 日期 | 状态 | 记录 |
|---|---|---|
| 2026-03-29 | `done` | 创建初版 spec，锁定 v1 边界、阶段计划、任务板和 artifact 验收清单。 |
| 2026-03-29 | `done` | 完成 P1 工程骨架：在 `code-scan-agent/` 下新增 `pyproject.toml`、`configs/settings.example.yaml`、`src/code_scan_agent/` 基础包与最小 `scan/resume/verify` CLI scaffold，并补充基础单元测试。 |
| 2026-03-29 | `done` | 按仓库整理要求，将已创建的 `code-scan` 项目文件整体迁移到 `code-scan-agent/` 子目录，并同步更新本 spec。 |
| 2026-03-29 | `done` | 完成 P2 模型与存储：新增 `models/*` 核心契约、`storage/artifact_store.py`、`storage/jsonl_writer.py`，并让当前 `scan` scaffold 落盘 `run_state.json`、`events.jsonl`、`summary.json`、`scanner_registry.json` 等基础 artifact，同时补齐序列化与落盘单元测试。 |
| 2026-03-29 | `done` | 创建并验证 `code-scan-agent` Conda 环境：使用 `/home/lb/miniconda3/bin/conda` 建立 Python 3.11 环境，安装项目、`pytest`、`pydantic`，并确认 `unittest` 与 `python -m pytest -q --capture=no` 均通过。 |
| 2026-03-29 | `done` | 完成 P3 架构与发现：新增 `ArchitectureAnalyzer`、`discovery/reuse.py`、`runner.py`、`validator.py`、内置 `scripts/discover_interfaces.py` 与能力声明，`scan` 现已生成 `architecture_profile.json`、`script_match.json`、`interfaces.json`、`validation_report.json`，并把运行状态推进到 `planning`。 |
| 2026-03-29 | `done` | 为 P3 补充最小 FastAPI fixture 与 discovery 单元测试，并验证 `python3 -m unittest discover -s /home/lb/source/learn-claude-code/code-scan-agent/tests/unit -q` 以及 `/home/lb/miniconda3/bin/conda run -n code-scan-agent python -m pytest /home/lb/source/learn-claude-code/code-scan-agent/tests/unit -q --capture=no` 均通过。 |
| 2026-03-29 | `done` | 完成 P4 任务与检查器：新增 `planning/task_builder.py`、可持久化 `TaskManager`、`checkers/base.py`、`callgraph.py`、`auth_checker.py`，`scan` 现已生成 `tasks.json`、`task_facts.jsonl`，并把运行状态推进到 `scanning` 且所有任务进入 `facts_ready`。 |
| 2026-03-29 | `done` | 为 P4 补充任务规划 / 任务状态 / checker 单元测试，并再次验证 `python3 -m unittest discover -s /home/lb/source/learn-claude-code/code-scan-agent/tests/unit -q` 与 `/home/lb/miniconda3/bin/conda run -n code-scan-agent python -m pytest /home/lb/source/learn-claude-code/code-scan-agent/tests/unit -q --capture=no` 均通过；另已验证真实 `scan` 命令可产出 `facts_ready` 任务与对应 artifact。 |
| 2026-03-29 | `done` | 完成 P5 Agent 执行链：新增 `prompts/scanners/authorization.md`、scanner registry frontmatter 校验、`MockDecisionProvider`、`ScannerExecutor`、`VerifierExecutor` 与 `FindingAggregator`，`scan` 现已生成 `findings.raw.jsonl`、`findings.candidates.json`、`findings.final.jsonl`。 |
| 2026-03-29 | `done` | 完成 P6 主编排与 CLI：`LeadOrchestrator` 已贯通 `scan/resume/verify`，支持基于 `tasks.json + run_state.json + events.jsonl` 恢复尾部阶段，并让 `verify` 单独重写最终发现；同时补齐 `summary.json` 中的 completed/candidate/final 计数字段。 |
| 2026-03-29 | `done` | 已验证新执行链：`python3 -m unittest discover -s /home/lb/source/learn-claude-code/code-scan-agent/tests/unit -q`、`/home/lb/miniconda3/bin/conda run -n code-scan-agent python -m pytest /home/lb/source/learn-claude-code/code-scan-agent/tests/unit -q --capture=no` 以及真实 CLI `scan/resume/verify` 在 FastAPI fixture 上均通过。 |
| 2026-03-29 | `done` | 完成 P7：新增 `tests/integration/test_scan_pipeline.py`，通过真实 CLI 固化 `scan -> resume -> verify` 闭环，并补充 `code-scan-agent/README.md` 中的 artifact 结构、mock fallback 语义与推荐验证命令。 |
| 2026-03-29 | `done` | 完成 T15：新增可选 `anthropic` provider，支持读取 `llm.api_key` 或 `ANTHROPIC_API_KEY` 发起真实结构化裁决请求；同时补充 provider 单元测试与“无凭证自动降级到 mock”的 App 级验证。 |

## 14. 下一步

当前 v1 任务已全部完成。后续若继续迭代，优先考虑：

1. 参照当前 `anthropic` 适配方式，为 `openai` / `dashscope` 增加同等的真实 provider 实现。
2. 在具备在线凭证的 CI 或手工验证环境中，补充 gated 的 provider 集成测试，覆盖真实网络调用链。
