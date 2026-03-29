# 实现专题：运行主线与模块落点

返回：[文档导航](../README.md) | [实现入口](../code-scan-implementation-details.md) | [项目总览](../code-scan-project-overview.md)

## 这篇文档回答什么

这篇文档聚焦两个问题：

- 一次扫描的运行主线如何映射到代码。
- 当前仓库里的核心模块分别应该承担什么职责。

## 运行主线

最小可运行链路可以压缩成下面几步：

1. CLI 接收请求并构造 `ScanRequest`。
2. `app.py` 组装配置、注册表、存储层和 orchestrator。
3. `LeadOrchestrator` 推进 Discovery、Planning、Checking、Scanning、Verifying。
4. 各阶段按约定写入 `artifacts/runs/<scan_id>/`。
5. `summary.json` 和 `findings.final.jsonl` 作为对外消费入口。

这里最重要的设计取舍是：把流程推进放在 Python 状态机里，而不是依赖一个全能 Lead Agent。

## 推荐的模块分工

- `cli.py`：命令入口，如 `scan`、`resume`、`verify`
- `app.py`：应用装配层
- `config.py`：配置读取与校验
- `orchestrator/lead.py`：主流程推进
- `orchestrator/task_manager.py`：任务状态和恢复
- `architecture/analyzer.py`：仓库画像分析
- `discovery/`：脚本复用、执行、校验
- `planning/task_builder.py`：任务生成
- `checkers/`：事实提取
- `agents/`：scanner / verifier 执行器
- `aggregation/`：候选结果归并和去重
- `storage/`：artifact 与 JSONL 写入

## 实现上的几个边界

- 机械扫描优先落 Python，不优先落 prompt。
- 高语义判断优先落 scanner / verifier，不优先落规则硬编码。
- 阶段之间优先传结构化对象和产物文件，不共享长对话。
- 默认先做单机、单工作区、单次扫描闭环。

## 什么时候看下一篇

- 想看核心对象和文件契约：[`models-and-contracts.md`](./models-and-contracts.md)
- 想看工具集合与执行器：[`tools-and-agent-executors.md`](./tools-and-agent-executors.md)
- 想看状态机和恢复：[`artifacts-state-and-roadmap.md`](./artifacts-state-and-roadmap.md)
- 想回到架构层：[`../architecture/system-overview.md`](../architecture/system-overview.md)
