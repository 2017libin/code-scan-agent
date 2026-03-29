# 实现专题：产物目录、状态机与落地顺序

返回：[文档导航](../README.md) | [实现入口](../code-scan-implementation-details.md) | [工具与执行器](./tools-and-agent-executors.md)

## 这篇文档回答什么

这篇文档聚焦“为什么要落这么多文件”，以及这些文件如何支持恢复、调试和迭代。

## 推荐的产物目录

每次扫描都建议固定写到：

`artifacts/runs/<scan_id>/`

这样同一次运行的所有输入输出都能自然收拢到一个目录。

## 关键产物

建议优先把下面这些文件视为稳定契约：

- `run_state.json`
- `events.jsonl`
- `architecture_profile.json`
- `script_match.json`
- `interfaces.json`
- `validation_report.json`
- `tasks.json`
- `task_facts.jsonl`
- `findings.raw.jsonl`
- `findings.final.jsonl`
- `summary.json`

文件的价值不只是“中间缓存”，更是恢复入口和复盘证据。

## 状态机建议

运行级别至少要知道：

- 当前跑到哪个阶段
- 阶段是否成功
- 是否允许恢复

任务级别至少要知道：

- 当前状态
- 已执行 attempt 数
- 失败原因摘要
- 对应 artifact 路径

## `resume` 的核心前提

`resume` 能否成立，不取决于 prompt 多聪明，而取决于这些产物是否可信：

- `tasks.json` 是否保留了状态快照
- `task_facts.jsonl` 是否能区分哪些任务已完成事实提取
- `findings.raw.jsonl` 是否能识别哪些 scanner 已经产出过结果
- `run_state.json` 是否记录了当前阶段和恢复入口

## 第一版落地顺序

推荐顺序通常是：

1. 先固定 artifact 目录和主链路文件。
2. 再补事件日志和任务状态。
3. 然后补 `resume`、重试和聚合去重。
4. 最后再扩 scanner、并发和更复杂的 Discovery 能力。

## 相关文档

- 看整体架构：[`../architecture/execution-governance.md`](../architecture/execution-governance.md)
- 看实现主链路：[`runtime-flow-and-module-map.md`](./runtime-flow-and-module-map.md)
- 看阶段范围约束：[`../specs/code-scan-v1-spec.md`](../specs/code-scan-v1-spec.md)
