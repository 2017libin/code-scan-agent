# 架构专题：系统总览与数据流

返回：[文档导航](../README.md) | [架构入口](../code-scan-agent-architecture.md) | [实现入口](../code-scan-implementation-details.md)

## 这篇文档回答什么

这篇文档只回答三个高层问题：

- 代码扫描系统为什么要采用“Python 控制面 + Agent 判断面”。
- 一次扫描从请求进入到最终结果落盘，主链路如何推进。
- 不同阶段之间通过哪些稳定产物交接。

如果你想看每个 Agent 的职责边界，继续读 [`agent-responsibilities.md`](./agent-responsibilities.md)。
如果你想看状态机、重试和 MVP 顺序，继续读 [`execution-governance.md`](./execution-governance.md)。

## 核心目标

- 先用 Python 处理机械、可重复、可校验的步骤。
- 再把高语义密度的判断交给 scanner 和 verifier。
- 让每个阶段都能落盘，便于恢复、复现和复盘。
- 让任务粒度尽量收敛到“单接口”，控制上下文污染和重试成本。

## 总体架构

系统可以看成一条固定主链路：

1. `LeadOrchestrator` 接收请求并初始化运行目录。
2. `ArchitectureAnalyzer` 识别仓库画像。
3. Discovery 链路匹配脚本、执行脚本并校验接口结果。
4. `TaskBuilder` 基于接口生成扫描任务。
5. checker 为每个任务提取事实和证据引用。
6. scanner 在隔离上下文中完成漏洞分析。
7. aggregation 做去重、归并和候选收敛。
8. verifier 对候选结果做最终裁决。
9. 结果写入 `findings.final.jsonl` 与 `summary.json`。

这条链路的重点不是“尽量多跑 Agent”，而是把 Agent 放在最难被规则化的位置。

## 端到端执行主线

一次扫描通常会产生下面这些关键产物：

- `architecture_profile.json`
- `script_match.json`
- `interfaces.json`
- `validation_report.json`
- `tasks.json`
- `task_facts.jsonl`
- `findings.raw.jsonl`
- `findings.candidates.json`
- `findings.final.jsonl`
- `summary.json`

这些产物组成一条明确的证据链。只要产物链稳定，失败恢复、增量验证和误报复盘都会容易很多。

## 数据交接原则

- Discovery 阶段关心“系统暴露了哪些接口”。
- Planning 阶段关心“哪些接口要按什么类别拆成任务”。
- Checker 阶段关心“有哪些结构化事实和证据可供判断”。
- Scanner 阶段关心“基于事实能否形成漏洞候选”。
- Verifier 阶段关心“候选是否成立、风险如何分级、如何去重”。

因此，阶段之间应该通过稳定对象交接，而不是共享一段越来越长的会话上下文。

## 和其他文档的关系

- 看模块职责：[`agent-responsibilities.md`](./agent-responsibilities.md)
- 看调度、风险和 MVP：[`execution-governance.md`](./execution-governance.md)
- 看代码落点：[`../implementation/runtime-flow-and-module-map.md`](../implementation/runtime-flow-and-module-map.md)
- 看 Discovery 细节：[`../discovery/current-pipeline.md`](../discovery/current-pipeline.md)
