# code-scan-agent 文档导航

这套文档按“渐进式披露”组织，尽量让阅读从“先找到入口”开始，而不是一上来就吞下几千行设计细节。

## 重要提示

- `longform/` 目录下的 `*-long.md` 文件是给人类补查细节的长文参考，不是给 agent 直接查看的工作上下文。
- 禁止 agent 直接把长文整篇读取到上下文，尤其不要一次性加载 `longform/` 下的任何长文参考文件。
- 必须先从入口页进入，再按当前任务需要逐步读取对应专题页。
- 如果只是改某一块功能，只读取该主题下的相关文档，不要把“架构 + Discovery + 实现 + 测试”整套一起加载。
- 只有在入口页和专题页都不足以回答问题时，才回溯到 `longform/` 中的长文参考按需查细节。

## 阅读顺序

1. 先读入口页，确认你要解决的是“总览”“架构”“Discovery”“实现”还是“测试”问题。
2. 再进入对应专题页，只加载当前任务真正需要的上下文。
3. 最后再看 `specs/`、测试指南和具体实现文件，避免过早展开。

## 快速入口

- 想先知道项目长什么样：[`code-scan-project-overview.md`](./code-scan-project-overview.md)
- 想理解多 Agent 分层与执行边界：[`code-scan-agent-architecture.md`](./code-scan-agent-architecture.md)
- 想只看 Discovery 机制：[`code-scan-discovery-framework-analysis.md`](./code-scan-discovery-framework-analysis.md)
- 想直接落代码结构与运行契约：[`code-scan-implementation-details.md`](./code-scan-implementation-details.md)
- 想跑测试或排查环境：[`testing/README.md`](./testing/README.md)
- 想看范围、约束和阶段性结论：[`specs/README.md`](./specs/README.md)

## 按任务找文档

- 新同学入门：
  [`code-scan-project-overview.md`](./code-scan-project-overview.md) ->
  [`code-scan-agent-architecture.md`](./code-scan-agent-architecture.md) ->
  [`code-scan-implementation-details.md`](./code-scan-implementation-details.md)
- 改 Discovery：
  [`code-scan-discovery-framework-analysis.md`](./code-scan-discovery-framework-analysis.md) ->
  [`discovery/current-pipeline.md`](./discovery/current-pipeline.md) ->
  [`discovery/framework-support.md`](./discovery/framework-support.md) ->
  [`discovery/improvement-roadmap.md`](./discovery/improvement-roadmap.md)
- 改运行时或编排：
  [`code-scan-agent-architecture.md`](./code-scan-agent-architecture.md) ->
  [`implementation/runtime-flow-and-module-map.md`](./implementation/runtime-flow-and-module-map.md) ->
  [`implementation/tools-and-agent-executors.md`](./implementation/tools-and-agent-executors.md)
- 改模型契约或产物格式：
  [`code-scan-implementation-details.md`](./code-scan-implementation-details.md) ->
  [`implementation/models-and-contracts.md`](./implementation/models-and-contracts.md) ->
  [`implementation/artifacts-state-and-roadmap.md`](./implementation/artifacts-state-and-roadmap.md)
- 跑回归或手工验证：
  [`testing/README.md`](./testing/README.md) ->
  [`python-testing-basics-for-code-scan.md`](./python-testing-basics-for-code-scan.md) ->
  [`code-scan-tests-guide.md`](./code-scan-tests-guide.md)

## 文档分层约定

- 顶层入口页：负责告诉你“这组文档解决什么问题”和“下一步去哪里看”。
- 专题页：负责按主题沉淀稳定知识，例如架构、Discovery、实现契约。
- `specs/`：负责记录范围、边界、阶段性决策和真实验证结论。
- 测试文档：负责解释“怎么跑”和“每个测试在保护什么”。

如果你准备补实现，优先把入口页当导航，不要把所有长文档一次性塞进上下文；`longform/` 下的长文参考只适合给人类局部补查。
