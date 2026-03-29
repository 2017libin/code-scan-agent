# 当前项目是否记录 Agent 执行信息分析

> 这是 `docs/longform/` 下的长文参考文件，仅供人类补查细节，不供 agent 直接整篇读取。agent 必须先从入口页开始，只能按需局部查阅本文件。

返回：[文档导航](./README.md)

## 结论

截至 2026-03-29，当前项目**不存在完整的 Agent 执行日志能力**，尤其是：

- 没有按 attempt 落盘的 LLM request transcript
- 没有按 attempt 落盘的 LLM response transcript
- 没有 tool call / tool result 事件日志
- 没有把 `agent_runs/` 目录真正用于保存 scanner / verifier 的执行记录

项目当前已经具备的是：

- 运行级状态与阶段事件
- 任务级状态变化事件
- discovery 脚本的 stdout / stderr 日志
- checker / scanner / verifier 的结构化产物结果

因此，如果问题是“当前项目是否已经记录 agent 执行时的信息，包括 LLM 请求与响应（含 tool 调用）”，答案是：

**没有。当前只记录扫描流程产物和部分阶段日志，不记录完整的 LLM 请求/响应 transcript，也不记录 tool 调用。**

## 一、当前真实已经落盘的内容

### 1. 运行目录会预创建 `agent_runs/` 和 `logs/`

`ArtifactStore.create_run_dir()` 会创建运行目录，并预先准备两个子目录：

- `agent_runs/`
- `logs/`

代码位置：

- [`src/code_scan_agent/storage/artifact_store.py`](../../src/code_scan_agent/storage/artifact_store.py)

关键实现：

- `create_run_dir()` 只负责建目录，不负责写 agent transcript 或 metrics。

这说明项目在目录结构上为 agent 可观测性留了位置，但**目前只是预留，没有接入实际写入逻辑**。

### 2. 主流程会写运行级 artifact 和事件流

`LeadOrchestrator` 当前会持续写入：

- `events.jsonl`
- `run_state.json`
- `summary.json`
- `tasks.json`
- `task_facts.jsonl`
- `findings.raw.jsonl`
- `findings.final.jsonl`

代码位置：

- [`src/code_scan_agent/orchestrator/lead.py`](../../src/code_scan_agent/orchestrator/lead.py)
- [`src/code_scan_agent/orchestrator/task_manager.py`](../../src/code_scan_agent/orchestrator/task_manager.py)

这些文件能回答的问题主要是：

- 当前扫描跑到哪个阶段
- 哪个任务开始、完成、失败
- 哪个 scanner 已产出结果
- 最终有哪些 raw findings / verified findings

但它们**不能回答**下面这些问题：

- 某次 scanner/verifier 实际发给模型的 prompt 是什么
- 模型返回了什么原始文本或结构化块
- 本次请求用了多少轮 LLM
- 有没有发生 tool 调用
- tool 参数和 tool 执行结果是什么

### 3. discovery 阶段存在一个脚本执行日志

`DiscoveryRunner.run()` 会把 discovery 脚本执行命令、返回码、stdout、stderr 写到：

- `logs/discovery.log`

代码位置：

- [`src/code_scan_agent/discovery/runner.py`](../../src/code_scan_agent/discovery/runner.py)

这属于**脚本执行日志**，不是 agent / LLM transcript。

## 二、当前没有记录的内容

### 1. ScannerExecutor / VerifierExecutor 只消费 provider 结果，不做执行留痕

`ScannerExecutor.run()` 的流程是：

1. 读取 prompt 文件
2. 调 `provider.build_scanner_decisions(...)`
3. 把结果转成 `RawFinding`

`VerifierExecutor.run()` 的流程是：

1. 调 `provider.build_verifier_decision(...)`
2. 把结果转成 `VerifiedFinding`

代码位置：

- [`src/code_scan_agent/agents/scanner_executor.py`](../../src/code_scan_agent/agents/scanner_executor.py)
- [`src/code_scan_agent/agents/verifier_executor.py`](../../src/code_scan_agent/agents/verifier_executor.py)

这两个执行器都**没有**做下面这些事情：

- 为每次 attempt 分配 `attempt_id`
- 创建 `agent_runs/<task_id>/<role>/...`
- 记录 prompt 副本
- 记录原始 response
- 记录 token 用量
- 记录 stop reason
- 记录 tool call / tool result

### 2. OpenAI provider 发送请求时没有任何日志持久化

`OpenAIDecisionProvider` 当前确实会向模型发请求：

- 优先走 `client.responses.create(...)`
- 必要时 fallback 到 `client.chat.completions.create(...)`

代码位置：

- [`src/code_scan_agent/agents/providers.py`](../../src/code_scan_agent/agents/providers.py)

但这里的实现只有：

- 组装 `system_prompt`
- 序列化 `user_payload`
- 发送请求
- 解析结构化 JSON

没有：

- 持久化 request payload
- 持久化 response 原文
- 提取并落盘 usage / token 信息
- 记录 response id、finish reason、latency

也就是说，**LLM 请求发生了，但没有被项目自己的日志系统记下来**。

### 3. 当前 runtime 根本没有把 tools 暴露给 OpenAI 请求

这是本次分析里最关键的一点。

当前 provider 的两条请求路径都没有传 `tools`：

- `responses.create(...)` 只传了 `model`、`instructions`、`input`、`temperature`、`max_output_tokens`、`text.format`
- `chat.completions.create(...)` 只传了 `model`、`max_tokens`、`temperature`、`messages`

这意味着当前 scanner / verifier 的 LLM 调用本身就是**无 tools 的纯结构化输出调用**。

直接影响是：

- 运行时不会发生 tool call
- 因而也不可能有 tool call transcript
- “含 tool 调用的请求与响应日志”在当前实现中不只是“没落盘”，而是**能力本身尚未接入**

## 三、代码里有“可观测性契约”，但没有接线

`src/code_scan_agent/models/runtime.py` 里已经定义了：

- `AgentRunRecord`
- `transcript_path`
- `allowed_tools`
- `llm_call_count`
- `tool_call_count`
- `prompt_tokens`
- `completion_tokens`

代码位置：

- [`src/code_scan_agent/models/runtime.py`](../../src/code_scan_agent/models/runtime.py)

这说明项目设计上已经考虑过 agent 级可观测性。

但从当前主流程看：

- 没有地方实例化 `AgentRunRecord`
- 没有地方写入 `transcript_path`
- 没有地方累计 `llm_call_count`
- 没有地方累计 `tool_call_count`
- `summary` 中相关统计字段也没有在 orchestrator 中更新

所以这些对象目前更像是**预留的数据契约**，而不是已生效的运行能力。

## 四、文档与实现之间的差距

现有实现文档里，多处明确写到执行器应该把 prompt、tool 调用和输出留痕。

例如：

- [`docs/implementation/tools-and-agent-executors.md`](../implementation/tools-and-agent-executors.md)
- [`docs/longform/code-scan-implementation-details-long.md`](./code-scan-implementation-details-long.md)

尤其备份实现文档中，已经明确给出目标路径：

- `artifacts/runs/<scan_id>/agent_runs/<task_id>/<role>/<attempt_id>.transcript.jsonl`

并要求记录：

- `llm_request`
- `llm_output`
- `tool_call`
- `tool_result`
- `attempt_completed`

这说明项目的**设计目标**是支持完整 agent transcript 的。

但从当前源码实现看，这部分仍处于：

- 数据模型已预留
- 目录已预留
- 文档已规划
- 运行时代码尚未实现

## 五、可以认为“已有日志”的范围边界

如果把“日志”定义得非常宽，当前项目确实有以下记录：

- `events.jsonl`：阶段与任务状态事件
- `logs/discovery.log`：discovery 子进程日志
- `findings.raw.jsonl` / `findings.final.jsonl`：执行结果产物

但如果问题聚焦在“agent 执行时的信息”，尤其是：

- LLM request
- LLM response
- tool 调用
- tool 返回
- token / 时延 / stop reason

那么当前实现应判定为：

**没有。**

## 六、最终判断

### 已有

- 运行级状态机与阶段事件
- 任务级生命周期事件
- discovery 脚本 stdout/stderr 日志
- scanner/verifier 最终结构化结果

### 缺失

- scanner / verifier 每次 attempt 的运行记录
- LLM 原始请求落盘
- LLM 原始响应落盘
- usage / token / latency 统计
- tool call / tool result 日志
- `agent_runs/` 下的 transcript、metrics、result 文件

## 七、结论一句话版

当前项目**没有实现**“记录 agent 执行时的 LLM 请求与响应（含 tool 调用）”这类日志能力；现阶段只实现了扫描流程级 artifact、任务事件流，以及 discovery 脚本日志。
