# Discovery 专题：当前不足与改进路线

返回：[文档导航](../README.md) | [Discovery 入口](../code-scan-discovery-framework-analysis.md) | [框架支持](./framework-support.md)

## 当前方案的主要优点

- 分层清晰：画像、脚本匹配、执行、校验各司其职。
- 静态解析友好：不依赖真实运行环境，更适合离线扫描。
- 对 Django / DRF 有专门适配，不只是简单装饰器扫描。
- 结果里保留了足够多的上下文，便于后续任务生成和复盘。

## 当前方案的主要不足

- 脚本能力声明是静态的，真实能力和声明可能逐渐脱节。
- 框架扩展点还偏硬编码，新增框架的维护成本不低。
- 动态路由和运行时注册的覆盖能力有限。
- `ArchitectureAnalyzer` 与 `DiscoveryValidator` 之间仍有“同源偏差”风险。
- 测试 fixture 更偏 FastAPI / Django / DRF，Flask 覆盖相对薄弱。

## 推荐的改进方向

- 把框架解析器从大文件规则拆成插件式能力，降低耦合。
- 让 capability metadata 更细粒度，并引入可验证字段。
- 补齐 Flask fixture 与专项单测。
- 在静态 AST 之外，增加轻量运行时探针作为补充通道。
- 让 validator 引入异源证据，而不是只重复使用同一批线索。
- 把路径规范化、入口归一化抽成公共层。

## 先做什么最划算

如果只选三件最值得马上做的事，建议优先：

1. 补齐 Flask 与边界语法测试，先把现有能力守住。
2. 拆 capability metadata，避免“脚本声明看起来支持，实际并不可靠”。
3. 给 validator 增加异源检查，降低同源偏差带来的虚假自信。

## 和 LLM 方案的关系

LLM 更适合作为“补脚本、修脚本、解释失败”的增强层，而不是替代整个 Discovery 基座。相关方案见 [`llm-enhancement-plan.md`](./llm-enhancement-plan.md)。
