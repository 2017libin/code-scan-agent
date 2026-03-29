# code-scan-agent 项目总览

这篇文档现在只保留“先建立心智模型”的入口信息。具体的目录设计、模块职责和执行链路，已经拆到子文档里，避免第一次阅读就被长篇细节淹没。

返回：[文档导航](./README.md) | [架构入口](./code-scan-agent-architecture.md) | [Discovery 入口](./code-scan-discovery-framework-analysis.md) | [实现入口](./code-scan-implementation-details.md)

## 先记住这 4 件事

- 这是一个“Python 工程骨架 + 脚本执行层 + Agent 适配层 + 结果存储层”的代码扫描项目。
- 主流程是：识别项目架构 -> 发现接口 -> 生成任务 -> 提取事实 -> 扫描判断 -> 聚合验证 -> 落盘产物。
- 运行入口以 CLI 为主，围绕 `scan`、`resume`、`verify` 三个子命令展开。
- 设计重点不是某个 Agent 的 prompt，而是稳定的目录约定、数据模型和产物协议。

## 怎么往下读

- 想先看推荐目录、模块边界和关键对象：
  [`project-overview/layout-and-modules.md`](./project-overview/layout-and-modules.md)
- 想看执行入口、主链路和 MVP 落地顺序：
  [`project-overview/execution-flow.md`](./project-overview/execution-flow.md)
- 想只看项目总览这一组文档的导航：
  [`project-overview/README.md`](./project-overview/README.md)

## 建议阅读路径

- 新同学第一次了解项目：
  先看这篇 -> [`project-overview/layout-and-modules.md`](./project-overview/layout-and-modules.md) -> [`code-scan-agent-architecture.md`](./code-scan-agent-architecture.md)
- 准备补运行主流程：
  先看这篇 -> [`project-overview/execution-flow.md`](./project-overview/execution-flow.md) -> [`code-scan-implementation-details.md`](./code-scan-implementation-details.md)
- 准备改接口发现或脚本生成：
  先看这篇 -> [`code-scan-discovery-framework-analysis.md`](./code-scan-discovery-framework-analysis.md)
- 准备跑回归：
  跳到 [`testing/README.md`](./testing/README.md)

## 什么时候回头看长文参考

只有在上面的入口页和专题页还不够时，再去 `docs/longform/code-scan-project-overview-long.md` 补查细节。`docs/longform/` 下的长文仅供人类补查，agent 禁止整篇读取，只能按需局部查阅。
