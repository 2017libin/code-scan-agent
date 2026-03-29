# Discovery 专题：LLM 增强方案

返回：[文档导航](../README.md) | [Discovery 入口](../code-scan-discovery-framework-analysis.md) | [改进路线](./improvement-roadmap.md)

## 什么时候需要 LLM 介入

当静态规则无法稳定覆盖目标仓库时，LLM 适合承担三类增强工作：

- 生成新的 discovery 脚本
- 修补已有脚本在边界语法上的缺陷
- 对校验失败给出更可读的原因和修复建议

它不适合直接替代 `ArchitectureAnalyzer -> runner -> validator` 这条主链路。

## 建议新增的组件

可以把 LLM 增强拆成几个清晰组件：

- `generator.py`：根据项目画像和失败样例生成新脚本。
- `repair.py`：针对已有脚本的失败结果做局部修补。
- `llm_validator.py`：在规则校验之外提供补充解释和异议线索。

这样仍然保留 Python 控制面，只是在局部能力空白处引入模型。

## LLM 需要看到什么

推荐只提供最小必要上下文：

- 项目画像摘要
- 当前脚本能力声明
- 失败样例或校验差异
- 目标输出契约

不建议直接把整仓库源码或全部历史对话一次性塞给模型。

## 新增产物建议

如果引入 LLM Discovery，建议新增这些 artifact：

- `generation_request.json`
- `repair_request.json`
- `discovery_attempts.jsonl`
- `llm_validation_report.json`

这样可以把“模型为什么生成这个脚本、修了什么、为什么还失败”都纳入复盘链路。

## 最小落地方案

更现实的顺序通常是：

1. 先保留现有静态 Discovery 不变。
2. 只在 `validator` 判定失败时触发 LLM 修补。
3. 先让 LLM 产出补丁建议或候选脚本，再由 Python 层执行和复验。
4. 等产物和回滚策略稳定后，再考虑生成全新脚本。

## 风险与约束

- 成本会增加，因此应只在失败分支触发。
- 错误修补可能引入新误报，因此必须复验。
- 没有结构化产物的 LLM 方案很难调试，因此日志和 artifact 不能省。

## 相关文档

- 落地 spec：[`../specs/code-scan-discovery-llm-enhancement-spec.md`](../specs/code-scan-discovery-llm-enhancement-spec.md)
- 当前流水线：[`current-pipeline.md`](./current-pipeline.md)
- 框架支持：[`framework-support.md`](./framework-support.md)
- 执行器与工具集合：[`../implementation/tools-and-agent-executors.md`](../implementation/tools-and-agent-executors.md)
