# Code Scan Discovery LLM Enhancement Spec

## 1. 文档目的

本文档用于把 [`../discovery/llm-enhancement-plan.md`](../discovery/llm-enhancement-plan.md) 收敛成当前仓库可执行的 Discovery LLM 优化方案，并明确第一阶段的实现边界、运行契约和验收标准。

这份 spec 重点解决三件事：

- 固化 LLM 在 Discovery 中的触发时机，而不是让它替代整条静态主链路。
- 定义生成、修补、解释失败三类能力的组件职责和 artifact 契约。
- 约束失败回滚、复验闭环和成本边界，避免引入“能生成但不可控”的黑盒流程。

## 2. 文档元信息

| 字段 | 值 |
|---|---|
| 项目名 | `code-scan-agent` |
| 目标能力 | `Discovery LLM enhancement` |
| 当前状态 | `proposed` |
| 最后更新 | `2026-03-29` |
| 当前负责人 | `Codex` |
| 主要依据 | `code-scan-agent/docs/discovery/llm-enhancement-plan.md` |
| 补充依据 | `code-scan-agent/docs/discovery/current-pipeline.md` |

## 3. 背景与问题陈述

当前 Discovery 流水线已经具备稳定骨架：

1. `ArchitectureAnalyzer` 识别项目画像。
2. `DiscoveryScriptResolver` 选择可复用脚本。
3. `DiscoveryRunner` 执行脚本并产出 `interfaces.json`。
4. `DiscoveryValidator` 做抽样复验并决定是否需要重新生成。

这条链路的优点是可解释、可复盘、离线友好，但在以下场景里仍然容易卡住：

- 仓库语法边界超出当前可复用脚本能力。
- `validator` 判定需要重新生成，但当前代码里还没有结构化的修补通道。
- 失败信息停留在“精度/召回不够”，没有进一步给出可读原因和下一步动作。

因此，LLM 的角色不应该是“直接输出接口列表替代 runner”，而应该是为当前静态基座补上三个缺口：

- 在没有合适脚本时生成候选脚本。
- 在已有脚本失败时给出局部修补版本。
- 在校验失败时补充更可读的失败解释和异议线索。

## 4. 目标与非目标

### 4.1 第一阶段必须实现

- 只在 Discovery 异常分支触发 LLM，不改变静态 happy path。
- 当 `DiscoveryScriptResolver` 找不到合适脚本时，可请求 LLM 生成候选 discovery 脚本。
- 当 `DiscoveryRunner` 执行失败，或 `ValidationReport.needs_regeneration=True` 时，可请求 LLM 修补已有脚本。
- 当校验失败时，额外生成结构化 `llm_validation_report.json`，帮助说明失败原因和建议动作。
- 所有 LLM 生成结果都必须经过 `runner -> validator` 重新执行和复验后才能被接受。
- 生成、修补、解释过程都必须留下结构化 artifact，支持复盘和调试。
- 整体流程必须 fail closed：超过尝试上限仍失败时，中止 Discovery，不把未验证结果传给 Planning。

### 4.2 第一阶段明确不做

- 不让 LLM 直接绕过 `DiscoveryRunner` 输出最终 `interfaces.json`。
- 不让 LLM 直接修改被扫描仓库源码。
- 不把整仓源码无裁剪地直接送给模型。
- 不自动把成功的候选脚本回写到仓库 `scripts/` 目录。
- 不把 LLM 触发改成默认全量执行路径。
- 不实现无限重试或多轮自主规划式自我修复。

## 5. 当前仓库适配决策

### 5.1 总体原则

- 继续保留 `ArchitectureAnalyzer -> resolver -> runner -> validator` 作为 Discovery 主骨架。
- Python 仍然是控制面；LLM 只产出候选脚本、补丁建议和失败解释。
- 当前 OpenAI-only 运行时约束继续生效，Discovery LLM 能力复用同一套模型配置，不新增第二套 provider 语义。
- 第一阶段不向 `settings.yaml` 暴露大量 Discovery LLM 配置项，优先采用代码内默认值控制成本和复杂度。

### 5.2 建议新增模块

建议在 [`src/code_scan_agent/discovery/`](../../src/code_scan_agent/discovery/) 下新增以下模块：

- `generator.py`
  - 基于项目画像、目标输出契约和上下文摘要生成新的候选 discovery 脚本。
- `repair.py`
  - 基于已有脚本、运行失败日志、校验差异和失败样例生成修补后的候选脚本。
- `llm_validator.py`
  - 在原有 `ValidationReport` 之外提供补充解释，输出失败原因、风险判断和下一步建议。

如需抽公共模型客户端，建议新增共享 OpenAI client factory，而不是复用 `DecisionProvider` 的 scanner/verifier 业务接口。

## 6. 端到端流程

### 6.1 无 LLM 介入的保留路径

1. `ArchitectureAnalyzer` 产出 `architecture_profile.json`。
2. `DiscoveryScriptResolver` 成功匹配现有脚本。
3. `DiscoveryRunner` 执行脚本并产出 `interfaces.json`。
4. `DiscoveryValidator` 通过复验，流程进入 Planning。

这条路径不应因为引入 LLM 而增加额外请求、额外 artifact 或额外失败面。

### 6.2 LLM 生成路径

当 `DiscoveryScriptResolver.resolve()` 抛出“无可复用脚本”错误时：

1. 构造 `generation_request.json`。
2. `generator.py` 生成候选 discovery 脚本和 sidecar capability metadata。
3. `DiscoveryRunner` 执行候选脚本。
4. `DiscoveryValidator` 复验候选结果。
5. 若通过，则接受该候选脚本并继续流程。
6. 若失败，则写入 `discovery_attempts.jsonl`，必要时交由 `repair.py` 进入一次修补流程。

### 6.3 LLM 修补路径

当出现以下任一条件时进入修补分支：

- `DiscoveryRunner` 执行脚本失败。
- `ValidationReport.needs_regeneration=True`。
- `ValidationReport` 中 `missing`、`mismatched`、`extra` 任一指标非零。

执行顺序如下：

1. 构造 `repair_request.json`。
2. `llm_validator.py` 基于失败上下文生成 `llm_validation_report.json`。
3. `repair.py` 产出修补后的候选脚本。
4. `DiscoveryRunner` 重新执行修补脚本。
5. `DiscoveryValidator` 再次复验。
6. 若仍失败且达到尝试上限，则终止 Discovery。

### 6.4 尝试上限与终止条件

第一阶段建议采用固定上限，避免成本和调试复杂度失控：

- 每次扫描最多 `1` 次生成尝试。
- 每次扫描最多 `1` 次修补尝试。
- 总计最多 `2` 次 LLM Discovery 相关请求链路。

达到上限后仍未获得通过复验的 `interfaces.json` 时：

- Discovery 阶段标记失败。
- 保留全部 artifact 供复盘。
- 不把低质量或未复验结果传入 `planning/task_builder.py`。

## 7. 触发策略与上下文裁剪

### 7.1 触发原则

- 默认只在失败分支触发，不在静态成功路径上增加成本。
- 优先走 `repair`，只有在没有可修补基础脚本时才走 `generator`。
- `llm_validator` 只在执行失败或复验失败时触发，不在成功路径产出冗余报告。

### 7.2 模型可见上下文

提供给模型的上下文必须限制在“最小必要集”，推荐包含：

- `architecture_profile.json` 的摘要版字段：
  - `languages`
  - `frameworks`
  - `route_styles`
  - `api_entrypoints`
  - `openapi_sources`
- 当前脚本能力声明或已有脚本路径
- 失败样例：
  - runner stderr / timeout 信息
  - validator 的 `missing` / `mismatched` / `extra`
  - 抽样命中的源码片段或接口差异
- 目标输出契约：
  - discovery 脚本入口参数约定
  - 输出必须为 JSON list
  - 单条接口记录必填字段

不建议传入：

- 整个项目源码全文
- 整个运行目录所有 artifact
- 历史多轮对话全文

## 8. Artifact 契约

### 8.1 新增运行期 artifact

以下文件建议写入 `artifacts/runs/<scan_id>/`：

- `generation_request.json`
- `repair_request.json`
- `discovery_attempts.jsonl`
- `llm_validation_report.json`

这些 artifact 的职责如下：

- `generation_request.json`
  - 记录生成型请求的输入摘要、触发原因、上下文预算和目标契约。
- `repair_request.json`
  - 记录修补型请求的输入摘要、失败证据、原始脚本引用和期望修复点。
- `discovery_attempts.jsonl`
  - 按时间顺序记录每次候选脚本的生成、执行、复验和接受/拒绝结果。
- `llm_validation_report.json`
  - 提供比 `validation_report.json` 更可读的失败解释和建议动作。

### 8.2 新增候选脚本落点

候选脚本和 sidecar metadata 建议写入：

```text
artifacts/generated/discovery/<scan_id>/
```

命名建议如下：

- `attempt-001-discover_interfaces.py`
- `attempt-001-discover_interfaces.meta.json`
- `attempt-002-discover_interfaces.py`

第一阶段不自动提升这些文件到仓库 `scripts/` 目录，只作为运行期候选产物保留。

### 8.3 建议字段

`generation_request.json` 最少应包含：

- `scan_id`
- `trigger`
- `attempt`
- `architecture_summary`
- `target_contract`
- `context_files`
- `output_script_path`

`repair_request.json` 最少应包含：

- `scan_id`
- `trigger`
- `attempt`
- `base_script_path`
- `base_script_digest`
- `runner_error`
- `validation_summary`
- `diff_examples`
- `output_script_path`

`discovery_attempts.jsonl` 每条最少应包含：

- `attempt`
- `kind`
- `script_path`
- `status`
- `started_at`
- `finished_at`
- `runner_success`
- `validator_success`
- `notes`

`llm_validation_report.json` 最少应包含：

- `verdict`
- `summary`
- `likely_causes`
- `evidence`
- `recommended_action`

## 9. 代码落点与集成方式

### 9.1 编排侧

建议把 LLM Discovery 编排挂在 [`lead.py`](../../src/code_scan_agent/orchestrator/lead.py) 当前 Discovery 相关辅助方法附近，形成如下决策顺序：

1. `_resolve_script()`
2. `_run_discovery()`
3. `_validate_discovery()`
4. 若失败，则调用新的 LLM Discovery 协调逻辑
5. 复跑 `_run_discovery()` 和 `_validate_discovery()`

这样可以最大限度复用现有 runner/validator，而不是再引入第二条平行流水线。

### 9.2 模型调用侧

由于当前 [`providers.py`](../../src/code_scan_agent/agents/providers.py) 的 `DecisionProvider` 明确面向 scanner/verifier 结构化决策，Discovery LLM 建议不要直接挤进这个协议。

更合适的做法是：

- 抽出共享的 OpenAI client 初始化逻辑。
- 新增 Discovery 专用请求封装层。
- 继续沿用“结构化 JSON 输出 + 本地 schema 校验 + 失败立即抛错”的调用风格。

### 9.3 数据模型侧

第一阶段至少建议新增以下模型对象：

- `DiscoveryGenerationRequest`
- `DiscoveryRepairRequest`
- `DiscoveryAttemptRecord`
- `LlmValidationReport`

这些对象应与现有 [`models/discovery.py`](../../src/code_scan_agent/models/discovery.py) 一样，保持可序列化、可校验、字段语义稳定。

## 10. 失败语义与回滚策略

- 候选脚本一旦执行失败，不覆盖上一次成功的 `interfaces.json`。
- 候选脚本一旦复验失败，不覆盖已有通过验证的 `script_match.json` 语义。
- 若主路径本来就没有成功产物，则整个 Discovery 阶段失败退出。
- `llm_validation_report.json` 只能作为解释层证据，不能单独决定接受结果。
- 最终接受条件始终是“候选脚本执行成功，且 `ValidationReport.needs_regeneration=False`”。

## 11. 测试策略

### 11.1 单元测试

需要覆盖至少以下场景：

- resolver 失败时会构造 `generation_request.json`
- runner 失败时会构造 `repair_request.json`
- validator 失败时会生成 `llm_validation_report.json`
- prompt 上下文会裁剪到最小必要集
- 超过尝试上限后会 fail closed
- 候选脚本失败不会污染已通过的结果

### 11.2 集成测试

建议补以下集成场景：

- 无复用脚本时，LLM 生成候选脚本并通过复验
- 现有脚本报错时，LLM 修补后通过复验
- 现有脚本产出错误接口时，LLM 修补后通过复验
- LLM 连续失败两次后，Discovery 阶段终止且 artifact 完整保留
- 静态 happy path 下，不触发任何 Discovery LLM 请求

### 11.3 测试依赖原则

- 默认继续使用 fake OpenAI SDK，不把真实网络请求设为回归前提。
- 只验证 Discovery LLM 的结构化请求/响应和复验闭环，不把测试写成 prompt wording 断言。
- 优先使用现有 fixture，再补一个专门用于“脚本失效/边界语法”的最小 fixture。

## 12. 验收标准

实现完成后，至少需要满足以下条件：

- 静态 Discovery 成功路径与当前行为保持兼容。
- 没有复用脚本时，系统可以生成候选脚本并进入复验闭环。
- runner 或 validator 失败时，系统可以生成修补脚本并重试一次。
- 所有 LLM Discovery 分支都会产出结构化 artifact。
- 未通过复验的候选结果不会进入 Planning。
- 超过尝试上限后，系统会明确失败而不是默默降级为不可靠结果。
- 单元测试和集成测试能覆盖生成、修补、解释失败三条路径。

## 13. 分阶段落地建议

建议按以下顺序推进：

1. 先补 artifact 模型和请求/尝试记录对象。
2. 接入 `repair.py`，优先打通“已有脚本失败时的修补闭环”。
3. 接入 `llm_validator.py`，让失败日志更可读。
4. 最后再接入 `generator.py`，处理“无可复用脚本”的新仓库场景。

这样可以先覆盖失败恢复价值最高的路径，再逐步扩到全新脚本生成。

## 14. 文件命名

本文档文件名固定为：

- `code-scan-discovery-llm-enhancement-spec.md`

这个命名强调它记录的是“Discovery 模块的 LLM 增强设计”，而不是泛化的模型接入方案。
