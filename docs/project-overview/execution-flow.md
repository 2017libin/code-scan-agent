# 项目总览：执行链路与 MVP

返回：[项目总览入口](../code-scan-project-overview.md) | [项目总览导航](./README.md) | [目录与模块](./layout-and-modules.md)

这篇聚焦“怎么跑起来”。如果你已经知道目录长什么样，但还想快速建立 CLI、执行顺序和 MVP 落地节奏的认知，就看这篇。

## 1. 推荐运行入口

第一版建议只提供 CLI 入口，不急着先做 Web 界面。

建议把全局运行参数和本次扫描输入分开管理，并遵循“约定大于配置”：

- `configs/settings.example.yaml` 保存模型配置、并发度、默认超时等全局参数。
- 运行目录默认固定为 `artifacts/runs/<scan_id>/`。
- 生成脚本默认固定写入 `artifacts/generated/`。
- CLI 参数负责保存 `project_root`、`categories`、`scan_id` 等运行时输入。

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

它们分别对应：

- `scan`：完整执行从接口发现到最终落盘的主流程
- `resume`：从失败任务恢复，避免整批从头跑
- `verify`：只重跑聚合与验证阶段，适合 prompt 调整后的复核

## 2. 主执行链路如何映射到代码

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

这条链路和数据流是一一对应的。一个很关键的原则是：层与层之间尽量只传结构化对象，不直接传未约束的自然语言文本。

## 3. 一次扫描的最小执行顺序

1. `cli.py` 解析输入参数并创建 `scan_id`，统一组装为 `ScanRequest`。
2. `app.py` 加载全局配置、扫描器注册表和运行时依赖。
3. `orchestrator/lead.py` 校验用户要求的扫描类别，并初始化 `ScanRunState`。
4. `architecture/analyzer.py` 产出 `architecture_profile.json`。
5. `discovery/reuse.py` 搜索可复用的 Python 接口发现脚本。
6. 如果脚本不存在或能力不匹配，则由 `discovery/generator.py` 生成补齐脚本并写入 `artifacts/generated/`。
7. `discovery/runner.py` 执行脚本并写出 `interfaces.json`。
8. `discovery/validator.py` 做抽样校验；必要时回到脚本修补或重生成阶段。
9. `planning/task_builder.py` 生成 `tasks.json`，并由 `orchestrator/task_manager.py` 维护状态快照。
10. `checkers/` 为每个任务提取事实、生成 `EvidenceRef`，并写入 `task_facts.jsonl`。
11. `agents/scanner_executor.py` 启动隔离扫描，输出 `ScannerDecision`。
12. `aggregation/` 合并原始发现并生成待验证候选集合。
13. `agents/verifier_executor.py` 输出 `VerifierDecision`。
14. `storage/` 将结果写入 `findings.final.jsonl`、运行摘要和恢复所需状态产物。

## 4. 第一版建议优先实现的文件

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

这些文件齐备后，已经足够跑通“接口发现 -> 任务生成 -> 单类漏洞扫描 -> 结果验证 -> JSONL 落盘”的最小闭环。

## 5. 继续往下看什么

- 想看多 Agent 分层原因：
  [`../code-scan-agent-architecture.md`](../code-scan-agent-architecture.md)
- 想看 Discovery 机制：
  [`../code-scan-discovery-framework-analysis.md`](../code-scan-discovery-framework-analysis.md)
- 想看实现契约：
  [`../code-scan-implementation-details.md`](../code-scan-implementation-details.md)
