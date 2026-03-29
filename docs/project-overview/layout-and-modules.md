# 项目总览：目录与模块

返回：[项目总览入口](../code-scan-project-overview.md) | [项目总览导航](./README.md) | [执行链路](./execution-flow.md)

这篇只保留“项目骨架”和“代码目录映射”的内容，适合先理解代码组织方式，再决定是否继续深入实现细节。

## 1. 推荐项目目录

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
│   ├── models/
│   ├── orchestrator/
│   ├── registry/
│   ├── discovery/
│   ├── planning/
│   ├── checkers/
│   ├── agents/
│   ├── aggregation/
│   ├── storage/
│   └── runtime/
├── artifacts/
│   ├── generated/
│   └── runs/
│       └── <scan_id>/
└── tests/
    ├── unit/
    ├── integration/
    └── fixtures/
```

这个布局背后的约定是：

- `scripts/` 放稳定、可单独执行的 Python 扫描脚本。
- `src/code_scan_agent/` 放主程序和编排逻辑。
- `prompts/` 放 Agent 提示模板，其中 `prompts/scanners/*.md` 同时承担 scanner 定义和 prompt 正文。
- `configs/settings.example.yaml` 只保留模型、并发度、超时等全局运行参数。
- `artifacts/runs/<scan_id>/` 存每次扫描的全部中间产物和最终结果。
- `artifacts/generated/` 存由 Agent 补齐生成的临时脚本。

## 2. 核心模块职责

- `cli.py`
  - 提供 `scan`、`resume`、`verify` 等命令行入口。
  - 负责解析用户输入、`scan_id` 和扫描类别。
- `app.py`
  - 组装全局运行参数、注册表、存储层和主编排器。
  - 适合给 CLI、HTTP API、CI Job 复用。
- `orchestrator/lead.py` 与 `orchestrator/task_manager.py`
  - `lead.py` 驱动完整流程。
  - `task_manager.py` 维护任务状态快照、失败记录和恢复入口。
- `architecture/`
  - 在脚本匹配前识别仓库语言、框架、路由风格和入口分布。
  - 产出 `ArchitectureProfile` 供 discovery 和复盘复用。
- `registry/`
  - 扫描 `prompts/scanners/*.md`，解析 scanner frontmatter。
  - 校验用户要求的漏洞类别是否已注册。
- `discovery/`
  - 优先复用现有 Python 接口发现脚本。
  - 必要时调用 Agent 生成新脚本，再执行并标准化接口结果。
- `planning/`
  - 把 `interfaces.json` 转成 `tasks.json`。
  - 负责补齐 `task_id`、状态和绑定扫描类别。
- `checkers/`
  - 做事实提取。
  - 输出参数来源、鉴权线索、危险 API、数据流节点和相关文件片段。
- `agents/`
  - 负责和模型交互。
  - 按扫描器类型加载对应 scanner prompt，并保证任务级上下文隔离。
- `aggregation/`
  - 对多个扫描器的结果做去重、归并和风险排序。
- `storage/`
  - 管理运行目录并统一写入 JSON/JSONL 产物。
- `runtime/`
  - 封装脚本执行、超时、重试、工作目录切换和命令日志。

## 3. 关键对象与文件契约

scanner 定义采用单文件约定：文件头放 frontmatter，正文放完整提示词。

```md
---
name: authorization
description: 检查接口是否存在鉴权缺失、对象级授权缺失或越权风险
---

你是一个专门分析鉴权与越权问题的扫描子智能体。
```

推荐约定如下：

- 文件路径使用 `prompts/scanners/<scanner_id>.md`
- `scanner_id` 默认使用文件名，例如 `authorization`
- frontmatter 最小只保留 `name` 和 `description`
- markdown 正文就是该 scanner 的 system prompt
- `registry/loader.py` 只解析 frontmatter 生成“可用 scanner 列表”
- `scanner_executor.py` 执行时再加载正文内容

第一版建议优先稳定下面这些对象和协议：

- `InterfaceRecord`
  - 至少包含 `interface_id`、`method`、`path`、`file_path`、`line`、`framework`
- `ScanTask`
  - 至少包含 `task_id`、`interface_id`、`requested_categories`、`status`、`retry_count`
- `TaskFacts`
  - 至少包含 `task_id`、`facts`、`relevant_files`、`checker_version`
- `RawFinding`
  - 至少包含 `task_id`、`scanner_id`、`based_on_facts`、`findings`
- `VerifiedFinding`
  - 至少包含 `interface_id`、`category`、`verdict`、`final_severity`、`confidence`、`recommendation`
- `ScannerDefinition`、`ScanRequest`、`ArchitectureProfile`、`ScriptCapability`、`ValidationReport`
  - 负责稳定注册表输入、架构画像、脚本能力声明和 discovery 校验闭环
- `EvidenceRef`
  - 把 checker 输出固定成“证据目录”，正文通过 `read_evidence_span(evidence_id)` 按需读取
- `ScanRunState`、`ScanEvent`、`TaskFailureRecord`
  - 负责运行级检查点、事件流和失败恢复
- `ScannerDecision`、`VerifierDecision`、`RepairResult`
  - 负责约束 scanner、verifier 和脚本修补环节的结构化输出

## 4. 继续往下看什么

- 想看执行入口和主链路：
  [`execution-flow.md`](./execution-flow.md)
- 想看更完整的实现契约：
  [`../code-scan-implementation-details.md`](../code-scan-implementation-details.md)
