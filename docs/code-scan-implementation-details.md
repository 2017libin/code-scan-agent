# code-scan-agent 实现入口

这篇文档现在作为实现专题入口，负责把“去哪里看代码落点、对象契约、工具集合、状态恢复”串起来。原来的超长实现说明已拆到 `docs/implementation/` 下。

返回：[文档导航](./README.md) | [项目总览](./code-scan-project-overview.md) | [架构入口](./code-scan-agent-architecture.md)

## 先看哪一篇

- 想把运行主线映射到代码目录：
  [`implementation/runtime-flow-and-module-map.md`](./implementation/runtime-flow-and-module-map.md)
- 想看核心对象、文件契约和 scanner frontmatter 约定：
  [`implementation/models-and-contracts.md`](./implementation/models-and-contracts.md)
- 想看工具集合、执行器和上下文治理：
  [`implementation/tools-and-agent-executors.md`](./implementation/tools-and-agent-executors.md)
- 想看 artifact、状态机、`resume` 和落地顺序：
  [`implementation/artifacts-state-and-roadmap.md`](./implementation/artifacts-state-and-roadmap.md)

## 实现最短结论

- 主流程应由 Python 状态机推进，而不是依赖一个全能 Lead Agent。
- 结构化对象和 artifact 契约比 prompt 文案更值得先稳定下来。
- `resume` 能否可靠，取决于任务状态和中间产物是否可复用。
- 第一版先把主链路跑通，再扩 scanner、并发和更复杂的 Discovery。

## 相关入口

- Discovery：[`code-scan-discovery-framework-analysis.md`](./code-scan-discovery-framework-analysis.md)
- 架构：[`code-scan-agent-architecture.md`](./code-scan-agent-architecture.md)
- Specs：[`specs/README.md`](./specs/README.md)
- 测试：[`testing/README.md`](./testing/README.md)
