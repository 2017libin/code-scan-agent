# Specs 导航

返回：[文档导航](../README.md) | [实现入口](../code-scan-implementation-details.md)

## 这些 spec 分别解决什么问题

- [`code-scan-v1-spec.md`](./code-scan-v1-spec.md)
  - 定义 v1 的范围、必须实现项和当前适配决策。
- [`code-scan-openai-only-provider-spec.md`](./code-scan-openai-only-provider-spec.md)
  - 记录运行时已经收敛为 OpenAI-only 的配置与失败语义。
- [`code-scan-discovery-llm-enhancement-spec.md`](./code-scan-discovery-llm-enhancement-spec.md)
  - 记录 Discovery 模块如何在失败分支引入 LLM 生成、修补和失败解释能力。
- [`code-scan-agent-execution-logging-spec.md`](./code-scan-agent-execution-logging-spec.md)
  - 记录 scanner / verifier attempt 的 transcript、metrics、result 与 run index 契约。
- [`code-scan-label-studio-e2e-spec.md`](./code-scan-label-studio-e2e-spec.md)
  - 记录真实项目上的基线验证与阶段性事实。
- [`code-scan-label-studio-online-provider-spec.md`](./code-scan-label-studio-online-provider-spec.md)
  - 记录真实项目结合在线 LLM provider 的线上化验证口径、问题分析和优化路径。

## 推荐阅读顺序

1. 先看 `v1 spec`，明确范围和阶段目标。
2. 如果你在改 Discovery 的 LLM 增强，先看 `discovery llm enhancement spec`。
3. 如果你在改 agent transcript / 观测性，再看 `agent execution logging spec`。
4. 如果你在改模型接入，再看 `openai-only provider spec`。
5. 如果你在评估真实项目效果，再看 `label studio e2e spec`。
6. 如果你在评估“真实项目 + 在线 provider”是否达到线上要求，再看 `label studio online provider spec`。

## 相关入口

- 项目总览：[`../code-scan-project-overview.md`](../code-scan-project-overview.md)
- 架构入口：[`../code-scan-agent-architecture.md`](../code-scan-agent-architecture.md)
- 实现入口：[`../code-scan-implementation-details.md`](../code-scan-implementation-details.md)
