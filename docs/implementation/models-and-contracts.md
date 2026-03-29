# 实现专题：核心对象与契约

返回：[文档导航](../README.md) | [实现入口](../code-scan-implementation-details.md) | [运行主线](./runtime-flow-and-module-map.md)

## 这篇文档回答什么

这篇文档只关心“层与层之间到底传什么”，避免后续因为对象漂移导致流程难以维护。

## 关键对象

建议重点稳定下面几类对象：

- `ArchitectureProfile`
- `ScriptMatch`
- `InterfaceRecord`
- `ScanTask`
- `TaskFacts`
- `RawFinding`
- `VerifiedFinding`
- `RunState` / `RuntimeEvent`

这些对象一起定义了从 Discovery 到最终报告的骨架。

## Discovery 侧契约

- `ArchitectureProfile` 负责描述仓库画像和证据。
- `ScriptMatch` 负责解释 discovery 脚本是如何被选中的。
- `InterfaceRecord` 负责统一接口格式，供 `TaskBuilder` 使用。

只要 `InterfaceRecord` 足够稳定，下游就不用关心接口最初来自哪个框架。

## 任务与事实契约

- `ScanTask` 负责绑定接口、扫描类别、状态和重试信息。
- `TaskFacts` 负责聚合单接口上的结构化事实与 `evidence_refs`。

这里最关键的约束是：checker 产出“事实”，scanner 产出“候选结论”，不要把两者混成一个对象。

## 结果契约

- `RawFinding` 是 scanner 的原始输出，允许保留一定冗余。
- `VerifiedFinding` 是 verifier 最终认可的结果，应更稳定、更适合对外消费。

聚合层正是把多份 `RawFinding` 收敛成 verifier 可处理的候选集合。

## Prompt / 注册表契约

`prompts/scanners/*.md` 同时承担两种角色：

- frontmatter：描述 scanner 类别、元数据与启用条件
- 正文：作为实际 scanner prompt 模板

这要求注册表加载器和 prompt 执行器共享一套清晰约定，而不是各自猜测文件格式。

## 继续阅读

- 看执行器怎么消费这些对象：[`tools-and-agent-executors.md`](./tools-and-agent-executors.md)
- 看这些对象如何落盘：[`artifacts-state-and-roadmap.md`](./artifacts-state-and-roadmap.md)
- 看任务生成与主链路：[`runtime-flow-and-module-map.md`](./runtime-flow-and-module-map.md)
