# Agent 执行日志现状

这篇文档保留“当前是否已经支持 agent 执行留痕”的最短结论，并把你直接带到新的 spec 与实现入口。

返回：[文档导航](./README.md) | [实现入口](./code-scan-implementation-details.md) | [Spec](./specs/code-scan-agent-execution-logging-spec.md)

## 这篇文档回答什么

它只回答一个问题：

- 当前项目是否已经记录 agent 执行时的信息，包括 LLM 请求、LLM 响应，以及 tool 调用

如果你想看这项能力补齐之前的完整差距分析，直接看历史备份：

- [`backup/agent-execution-logging-analysis-backup.md`](./backup/agent-execution-logging-analysis-backup.md)

## 先看结论

- 目前**已经支持** scanner / verifier 的 attempt 级日志能力。
- 目前**已经支持**按次落盘的 LLM request / response transcript。
- 目前**已经支持**从 OpenAI response 中抽取 `tool_call` / `tool_result` 事件。
- 当前真正新增的主入口在 `agent_runs/` 目录和 `agent_runs/index.jsonl`。

## 当前已落地的记录

- 每次 scanner / verifier attempt 会写：
  - `context.json`
  - `transcript.jsonl`
  - `metrics.json`
  - `result.json`
- 所有 attempt 会汇总进：
  - `agent_runs/index.jsonl`
- `summary.json` 会回填：
  - `agent_attempt_count`
  - `llm_call_count`
  - `tool_call_count`

主要代码位置：

- [`src/code_scan_agent/agents/observability.py`](../src/code_scan_agent/agents/observability.py)
- [`src/code_scan_agent/agents/providers.py`](../src/code_scan_agent/agents/providers.py)
- [`src/code_scan_agent/agents/scanner_executor.py`](../src/code_scan_agent/agents/scanner_executor.py)
- [`src/code_scan_agent/agents/verifier_executor.py`](../src/code_scan_agent/agents/verifier_executor.py)
- [`src/code_scan_agent/orchestrator/lead.py`](../src/code_scan_agent/orchestrator/lead.py)

## 仍然需要注意的边界

- 当前 provider 依然**没有**把 `tools=` 真正传给 scanner / verifier 的 OpenAI 请求。
- 所以这次实现补齐的是“日志与 transcript 能力”，不是“完整 tool runtime”。
- 在默认闭环里，`allowed_tools` 和 `tool_call_count` 通常仍是 `0`。

## 接下来应该看哪里

- 想看稳定契约和验收口径：
  [`specs/code-scan-agent-execution-logging-spec.md`](./specs/code-scan-agent-execution-logging-spec.md)
- 想看执行器职责边界：
  [`implementation/tools-and-agent-executors.md`](./implementation/tools-and-agent-executors.md)
- 想看历史缺口论证过程：
  [`backup/agent-execution-logging-analysis-backup.md`](./backup/agent-execution-logging-analysis-backup.md)
