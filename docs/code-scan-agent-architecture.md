# code-scan-agent 架构入口

这篇文档现在只保留架构导航和最短结论，详细内容已经拆到 `docs/architecture/` 下，避免一次加载过多设计上下文。

返回：[文档导航](./README.md) | [项目总览](./code-scan-project-overview.md) | [实现入口](./code-scan-implementation-details.md)

## 先看哪一篇

- 想先理解整体链路和产物交接：
  [`architecture/system-overview.md`](./architecture/system-overview.md)
- 想看 `LeadOrchestrator`、checker、scanner、verifier 的职责边界：
  [`architecture/agent-responsibilities.md`](./architecture/agent-responsibilities.md)
- 想看状态机、风险控制和第一版实施顺序：
  [`architecture/execution-governance.md`](./architecture/execution-governance.md)

## 架构最短结论

- Python 负责控制面，Agent 负责局部语义判断。
- Discovery、Planning、Checking、Aggregation 应该尽量结构化和可复验。
- Scanner 和 verifier 应该工作在隔离上下文里，避免任务间污染。
- 产物链必须稳定落盘，否则 `resume`、复盘和误报分析都会很脆弱。

## 相关入口

- Discovery：[`code-scan-discovery-framework-analysis.md`](./code-scan-discovery-framework-analysis.md)
- 实现细节：[`code-scan-implementation-details.md`](./code-scan-implementation-details.md)
- Specs：[`specs/README.md`](./specs/README.md)
- 测试文档：[`testing/README.md`](./testing/README.md)
