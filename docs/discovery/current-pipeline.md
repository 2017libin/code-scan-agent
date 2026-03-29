# Discovery 专题：当前流水线

返回：[文档导航](../README.md) | [Discovery 入口](../code-scan-discovery-framework-analysis.md) | [实现入口](../code-scan-implementation-details.md)

## 这篇文档回答什么

这篇文档只解释当前 Discovery 主链路怎么跑，不展开框架细节和改进方案。

## 当前固定流水线

Discovery 目前可以理解成四步闭环：

1. `architecture/analyzer.py` 识别仓库画像，产出 `architecture_profile.json`。
2. `discovery/reuse.py` 根据画像匹配可复用 discovery 脚本，产出 `script_match.json`。
3. `discovery/runner.py` 执行脚本或源码扫描，产出 `interfaces.json`。
4. `discovery/validator.py` 对结果做抽样校验，必要时触发修补或重跑，产出 `validation_report.json`。

## 每一步分别负责什么

- `ArchitectureAnalyzer` 负责“这个仓库像什么”。
- `DiscoveryScriptResolver` 负责“谁最适合来发现接口”。
- `runner` 负责“把接口真正抽出来”。
- `validator` 负责“判断抽取结果能不能继续往下游传”。

这比“单次脚本扫描完就算完成”更可靠，因为它显式把质量校验放进了流程里。

## 当前实现里的关键输入

画像和匹配时通常会参考这些信号：

- 语言和框架 import
- 路由声明风格
- 入口文件分布
- OpenAPI 或其他接口描述产物
- 轻量静态扫描得到的已有接口证据

## 当前实现里的关键输出

Discovery 阶段最重要的不是“找到所有接口”，而是给后续阶段稳定输入：

- `interfaces.json` 要足够统一，才能安全生成任务。
- `validation_report.json` 要足够明确，才能知道该接受还是回滚结果。
- `script_match.json` 要足够可解释，才能复盘为什么某个脚本被选中。

## 和其他文档的关系

- 看不同框架怎么抽接口：[`framework-support.md`](./framework-support.md)
- 看当前不足和改造方向：[`improvement-roadmap.md`](./improvement-roadmap.md)
- 看 LLM 介入方案：[`llm-enhancement-plan.md`](./llm-enhancement-plan.md)
- 看实现落点：[`../implementation/runtime-flow-and-module-map.md`](../implementation/runtime-flow-and-module-map.md)
