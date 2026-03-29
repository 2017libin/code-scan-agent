# 实现专题：工具集合与 Agent 执行器

返回：[文档导航](../README.md) | [实现入口](../code-scan-implementation-details.md) | [对象契约](./models-and-contracts.md)

## 这篇文档回答什么

这篇文档聚焦执行层设计：哪些工具该暴露给哪个角色，checker / scanner / verifier 怎么衔接。

## 固定工具集合

第一版更适合使用固定 profile，而不是动态拼装 action space：

- Script Planner tools
- Scanner Agent tools
- Verifier Agent tools

固定 profile 的价值在于：

- 权限边界更清晰
- prompt 更稳定
- 失败行为更容易复盘
- token 与日志统计更容易比较

## Checker、Scanner、Verifier 如何衔接

推荐的衔接顺序是：

1. checker 先提结构化事实和证据引用。
2. scanner 只读取当前任务需要的事实与证据。
3. aggregation 对 scanner 结果做去重和归并。
4. verifier 在收敛后的候选上做最终裁决。

这样可以避免 verifier 面对大量原始噪声，也能让 checker 结果在多个 scanner 之间复用。

## 上下文预算与证据读取

执行器侧要坚持两个原则：

- 先给证据目录，再按需读取正文。
- 一个任务只加载与当前接口、当前类别高度相关的文件片段。

如果把整仓库源码、全部检查结果和历史对话一次性塞进 scanner，上下文污染几乎不可避免。

## retry / resume 的执行器要求

只要任务级别的身份信息足够稳定，执行器就应该支持：

- 失败重试时重新注入任务身份
- 中断恢复时继续沿用原有 task id 和 artifact 路径
- 把每次 attempt 的 prompt、tool 调用和输出都留痕

## 和其他文档的关系

- 看模块和主链路：[`runtime-flow-and-module-map.md`](./runtime-flow-and-module-map.md)
- 看产物与状态机：[`artifacts-state-and-roadmap.md`](./artifacts-state-and-roadmap.md)
- 看 Discovery 的 LLM 增强：[`../discovery/llm-enhancement-plan.md`](../discovery/llm-enhancement-plan.md)
