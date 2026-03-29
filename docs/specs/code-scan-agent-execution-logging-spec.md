# Code Scan Agent Execution Logging Spec

## 1. 文档目的

本文档用于固化 `code-scan-agent` 当前已经落地的 agent 执行日志能力，覆盖 scanner / verifier 在运行时的：

- attempt 级上下文落盘
- LLM request / response transcript
- response 内 tool call / tool result 事件抽取
- metrics / result / run index 汇总

本文直接承接 [`agent-execution-logging-analysis.md`](../agent-execution-logging-analysis.md) 的缺口分析，并记录本轮实现后的稳定契约。

## 2. 文档元信息

| 字段 | 值 |
|---|---|
| 项目名 | `code-scan-agent` |
| 目标能力 | `agent execution logging` |
| 当前状态 | `implemented` |
| 最后更新 | `2026-03-29` |
| 当前负责人 | `Codex` |
| 主要依据 | `code-scan-agent/docs/agent-execution-logging-analysis.md` |
| 补充依据 | `code-scan-agent/docs/implementation/tools-and-agent-executors.md` |

## 3. 本次实现范围

### 3.1 已实现

- 每次 scanner 执行都会生成独立 attempt 日志
- 每次 verifier 对单个 candidate 的裁决都会生成独立 attempt 日志
- 每个 attempt 都会写 `context / transcript / metrics / result`
- 每次 OpenAI request 都会把请求参数写入 transcript
- 每次 OpenAI response 都会把原始响应快照、结构化 payload、usage、finish reason、耗时写入 transcript
- 当 response 中存在 `tool_calls`、`function_call`、`function_call_output` 等块时，会追加 `tool_call` / `tool_result` 事件
- 每个 attempt 结束后都会追加一条 `AgentRunRecord` 到 `agent_runs/index.jsonl`
- `summary.json` 会回填 `agent_attempt_count / llm_call_count / tool_call_count`
- 新的 `scan` 在重用同一个 `scan_id` 时，会先清空旧的 `agent_runs/` 内容，避免跨运行污染

### 3.2 本次明确不做

- 不在 scanner / verifier runtime 中真正开放可执行 tools
- 不在本次实现中引入多轮 tool execution loop
- 不新增 transcript 压缩、context compacting 或 sidecar blob 分流
- 不改单条 finding 的业务协议

说明：

- 当前 runtime 依然没有把 `tools=` 传给 OpenAI SDK，所以正常闭环下 `allowed_tools` 和 `tool_call_count` 默认仍为 `0`
- 这次实现解决的是“如果有 LLM 交互，就要能完整留痕”；它不等于“已经把 tool runtime 接入 scanner / verifier”

## 4. 目录与文件契约

每次运行会在：

`artifacts/runs/<scan_id>/agent_runs/`

下新增以下结构：

```text
agent_runs/
├── index.jsonl
└── <task_id>/
    ├── scanner/
    │   └── <agent_name>.attempt-001.{context,transcript,metrics,result}.json*
    └── verifier/
        └── verifier.attempt-001.{context,transcript,metrics,result}.json*
```

其中：

- `index.jsonl`
  - 按 attempt 追加 `AgentRunRecord`
- `*.context.json`
  - 记录角色、模型、tool profile、输入上下文与 sidecar 路径
- `*.transcript.jsonl`
  - 记录事件流，是复盘入口
- `*.metrics.json`
  - 记录调用次数、token、wall time、stop reason、parse success
- `*.result.json`
  - 成功时记录 `ScannerDecision[]` 或 `VerifierDecision`
  - 失败时记录错误类型、错误消息和可能的部分结果

## 5. Transcript 事件类型

当前实现会写入这些事件：

- `attempt_started`
- `llm_request`
- `llm_output`
- `llm_error`
- `llm_fallback`
- `tool_call`
- `tool_result`
- `attempt_completed`

字段约束：

- 所有事件都带 `attempt_id / scan_id / task_id / role / agent_name / created_at`
- `llm_request` 至少包含 `provider / transport / model / request`
- `llm_output` 至少包含 `latency_ms / usage / finish_reason / raw_response`
- `tool_call` 至少包含 `name`，有 `call_id` 时同时记录
- `attempt_completed` 至少包含 `status / stop_reason / metrics_path / result_path`

## 6. 执行时机

### 6.1 Scanner

- 粒度：`一个 task` 上的 `一个 scanner`
- 调用入口：
  [`scanner_executor.py`](../../src/code_scan_agent/agents/scanner_executor.py)
- attempt 成功结果：
  - `result.json` 保存 `{"decisions": [...]}` 
  - `findings.raw.jsonl` 继续保存业务侧 `RawFinding`

### 6.2 Verifier

- 粒度：`一个 candidate`
- 调用入口：
  [`verifier_executor.py`](../../src/code_scan_agent/agents/verifier_executor.py)
- attempt 成功结果：
  - `result.json` 保存 `{"decision": ...}`
  - `findings.final.jsonl` 继续保存业务侧 `VerifiedFinding`

## 7. Provider 日志钩子

日志钩子接在：

- [`providers.py`](../../src/code_scan_agent/agents/providers.py)

覆盖两条请求路径：

- `responses.create(...)`
- `chat.completions.create(...)`

行为约定：

1. 请求发送前先写 `llm_request`
2. 请求失败时写 `llm_error`
3. 响应返回后写 `llm_output`
4. 若触发 responses -> chat fallback，再写 `llm_fallback`
5. 若响应中带有 tool 相关块，再补写 `tool_call / tool_result`

## 8. 汇总与对外可见行为

`summary.json` 当前会根据 `agent_runs/index.jsonl` 聚合：

- `agent_attempt_count`
- `llm_call_count`
- `tool_call_count`

CLI / App 返回结果中的 `payload.completed_artifacts` 会把：

- `agent_runs/index.jsonl`

视为已完成产物之一。

## 9. 代码落点

本次实现主要落在以下文件：

- [observability.py](../../src/code_scan_agent/agents/observability.py)
  - 新增 `AgentRunLogger`
- [providers.py](../../src/code_scan_agent/agents/providers.py)
  - 接入 request / response / fallback / tool event 日志
- [scanner_executor.py](../../src/code_scan_agent/agents/scanner_executor.py)
  - 为 scanner attempt 创建 context / metrics / result
- [verifier_executor.py](../../src/code_scan_agent/agents/verifier_executor.py)
  - 为 verifier attempt 创建 context / metrics / result
- [app.py](../../src/code_scan_agent/app.py)
  - 把 `ArtifactStore` 注入执行器
- [lead.py](../../src/code_scan_agent/orchestrator/lead.py)
  - 重置 `agent_runs/`、汇总 summary、透传 `scan_dir`

## 10. 测试与验收口径

当前实现的验收标准如下：

- `scan` 完成后必须存在 `agent_runs/index.jsonl`
- 至少一条 scanner transcript 存在 `attempt_started / llm_request / llm_output / attempt_completed`
- `summary.json` 中的 `agent_attempt_count / llm_call_count / tool_call_count` 会更新
- provider 在 logger 存在时，能把 response 里的 `tool_call` 抽取到 transcript
- `resume` / `verify` 继续沿用同一套 attempt 目录约定

对应测试覆盖：

- [`tests/unit/test_code_scan_cli.py`](../../tests/unit/test_code_scan_cli.py)
- [`tests/unit/test_code_scan_providers.py`](../../tests/unit/test_code_scan_providers.py)
- [`tests/integration/test_scan_pipeline.py`](../../tests/integration/test_scan_pipeline.py)
