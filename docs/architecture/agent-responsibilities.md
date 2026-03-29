# 架构专题：Agent 分层与职责边界

返回：[文档导航](../README.md) | [架构入口](../code-scan-agent-architecture.md) | [系统总览](./system-overview.md)

## 这篇文档回答什么

这篇文档聚焦“谁负责什么”，避免把控制逻辑、事实提取和漏洞判断混在一起。

## `LeadOrchestrator`

`LeadOrchestrator` 是全局协调者，但不是一个无限循环的总 Agent。它更像显式状态机，负责：

- 接收用户请求和扫描类别。
- 加载 scanner 注册表并校验输入。
- 推进 Discovery、Planning、Checking、Scanning、Verifying 的固定阶段。
- 维护运行状态、重试入口和产物写入。

它不直接承担细粒度漏洞判断，也不应该替代 checker 和 verifier 的职责。

## Discovery 相关角色

Discovery 链路里至少有四种不同职责：

- `ArchitectureAnalyzer`：判断仓库像什么项目。
- `DiscoveryScriptResolver` / `reuse.py`：判断现有脚本能不能复用。
- `runner.py`：真正执行接口提取。
- `validator.py`：判断提取结果是否可信，是否需要修补或重跑。

如果未来引入 LLM 生成或修补 discovery 脚本，也应该把它放在“辅助角色”，而不是把整条链路都交给模型自由发挥。

## TaskBuilder 与 TaskManager

- `TaskBuilder` 负责把接口列表转成可执行任务。
- `TaskManager` 负责任务状态快照、失败记录、重试计数和恢复入口。

这两层把“任务定义”和“任务执行状态”分开，能明显降低 `resume` 逻辑的复杂度。

## Checker、Scanner、Verifier

- checker：抽结构化事实，不直接下最终风险结论。
- scanner：围绕单接口和单类别做局部判断，产出候选 finding。
- verifier：在聚合后的候选上做裁决、降噪和风险定级。

这样分层的好处是：

- checker 可复用，可脱离模型独立演进。
- scanner 只需要处理局部上下文，更容易稳定。
- verifier 拿到的是收敛后的候选，而不是整仓库噪声。

## 上下文隔离原则

任务级隔离是这套架构的重要前提：

- 每个接口任务尽量单独扫描。
- 不同 scanner 之间默认不共享长对话。
- Agent 只按需读取证据正文，先看证据目录，再按 `evidence_id` 拉取片段。

这样可以显著降低无关文件、无关接口和无关漏洞类别带来的污染。

## Prompt 与运行治理

Prompt 应该服务于固定职责，而不是承载整个系统设计：

- Discovery 侧 prompt 只负责脚本补齐、修补和结果解释。
- Scanner prompt 只负责单接口漏洞判断。
- Verifier prompt 只负责候选裁决和最终结论整理。

和 prompt 配套的应该是稳定的工具权限、可观测日志和清晰失败语义。

## 继续阅读

- 看主链路和数据流：[`system-overview.md`](./system-overview.md)
- 看调度、风险和 MVP：[`execution-governance.md`](./execution-governance.md)
- 看执行器和工具集合：[`../implementation/tools-and-agent-executors.md`](../implementation/tools-and-agent-executors.md)
