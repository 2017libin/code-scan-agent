# 架构专题：执行治理、风险与 MVP 计划

返回：[文档导航](../README.md) | [架构入口](../code-scan-agent-architecture.md) | [职责边界](./agent-responsibilities.md)

## 这篇文档回答什么

这篇文档聚焦运行时治理问题：怎么调度、怎么恢复、哪些风险要先控制、第一版先做什么。

## 调度策略

第一版建议坚持“串行优先，受控并发”：

- Discovery 和验证链路优先串行，保证闭环稳定。
- 单接口任务天然适合逐个推进，并在后续按配额引入并发。
- scanner 并发应受模型额度、成本预算和运行日志能力约束。

先把状态、落盘和错误语义做稳，再扩并发，通常比一开始追求吞吐更划算。

## 任务状态与恢复

建议至少保留下面这些状态：

- `pending`
- `running`
- `facts_ready`
- `completed`
- `failed`

恢复时只依赖已落盘产物，而不依赖内存态推断。这样 `resume` 才能真正跨进程、跨中断恢复。

## 风险控制点

优先关注四类风险：

- 误报：靠 checker 事实、聚合层规则和 verifier 交叉压噪。
- 上下文污染：靠单接口隔离、按需读证据和固定工具集合控制。
- 成本与时延：靠阶段化落盘、受控并发和失败快速短路控制。
- Discovery 偏差：靠 `validation_report.json` 和后续修补闭环控制。

## 第一版推荐顺序

如果只做最小可运行版本，优先顺序可以是：

1. 跑通 `scan -> discovery -> tasks -> checker -> scanner -> verifier -> summary` 主链路。
2. 固化 `artifacts/runs/<scan_id>/` 的产物契约。
3. 补 `resume` 和任务状态机。
4. 补聚合去重、scanner 扩展点和更细的验证策略。
5. 最后再考虑 LLM 补脚本、并发优化和更复杂的框架支持。

## 何时进入更深一层

- 需要看状态机和产物落盘：[`../implementation/artifacts-state-and-roadmap.md`](../implementation/artifacts-state-and-roadmap.md)
- 需要看 Discovery 风险：[`../discovery/improvement-roadmap.md`](../discovery/improvement-roadmap.md)
- 需要看具体代码分布：[`../implementation/runtime-flow-and-module-map.md`](../implementation/runtime-flow-and-module-map.md)
