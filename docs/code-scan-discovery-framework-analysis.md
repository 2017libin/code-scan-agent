# code-scan-agent Discovery 入口

这篇文档现在作为 Discovery 专题入口，详细内容已经拆到 `docs/discovery/` 下，按“当前机制 -> 框架支持 -> 改造路线 -> LLM 增强”组织。

返回：[文档导航](./README.md) | [架构入口](./code-scan-agent-architecture.md) | [实现入口](./code-scan-implementation-details.md)

## 先看哪一篇

- 想先知道 Discovery 主链路怎么跑：
  [`discovery/current-pipeline.md`](./discovery/current-pipeline.md)
- 想看 FastAPI、Flask、Django、DRF 是怎么抽接口的：
  [`discovery/framework-support.md`](./discovery/framework-support.md)
- 想看当前不足和优先改造项：
  [`discovery/improvement-roadmap.md`](./discovery/improvement-roadmap.md)
- 想看 LLM 介入 Discovery 的方式：
  [`discovery/llm-enhancement-plan.md`](./discovery/llm-enhancement-plan.md)

## Discovery 最短结论

- 当前 Discovery 已经不是单步脚本执行，而是“画像 -> 匹配 -> 执行 -> 校验”的闭环。
- 对 FastAPI / Flask / Django / DRF 已有静态解析基础，但对动态注册仍有限。
- LLM 更适合作为补脚本和修脚本的增强层，不适合替代整个 Discovery 基座。

## 相关入口

- 项目总览：[`code-scan-project-overview.md`](./code-scan-project-overview.md)
- 架构专题：[`code-scan-agent-architecture.md`](./code-scan-agent-architecture.md)
- 实现专题：[`code-scan-implementation-details.md`](./code-scan-implementation-details.md)
- 测试与验证：[`testing/README.md`](./testing/README.md)
