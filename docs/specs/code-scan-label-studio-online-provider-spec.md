# Code Scan Label Studio Online Provider Spec

## 1. 文档目的

这份 spec 用来定义一个更接近线上真实业务的验证目标：

- 目标项目使用本地真实仓库 `/home/lb/source/label-studio`
- `code-scan-agent` 使用在线 `llm.provider=openai`
- 按真实运行方式完成 `scan -> resume -> verify`
- 出现问题时，必须能依赖持久化 artifacts 与文档事实完成复盘和优化

本文不再只回答“能不能扫到 Label Studio”，而是回答：

- 真实项目 discovery 是否已经足够可用
- 在线 provider 链路是否已经足够稳定
- 二者组合后，是否已经满足线上真实项目环境的最低要求

## 2. 文档元信息

| 字段 | 值 |
|---|---|
| 项目名 | `code-scan-agent` |
| 目标能力 | `Label Studio online-provider production-like validation` |
| 当前状态 | `in_progress` |
| 最后更新 | `2026-03-30` |
| 当前负责人 | `Codex` |
| 主要依据 | `docs/specs/code-scan-label-studio-e2e-spec.md` |
| 补充依据 | `docs/specs/code-scan-openai-only-provider-spec.md` |
| 观测依据 | `docs/specs/code-scan-agent-execution-logging-spec.md` |

## 3. 场景定义

### 3.1 本次要模拟的真实业务场景

这里的“上线真实业务场景”指的是：

- 被扫描对象不是仓库内 fixture，而是本地真实项目 `/home/lb/source/label-studio`
- LLM 决策不是 fake SDK，而是在线 provider 的真实请求
- 执行方式不是一次性 demo，而是标准 artifact-first 闭环：
  - `scan`
  - `resume`
  - `verify`
- 失败后不能只靠终端输出，而要能根据落盘的 `run_state.json`、`events.jsonl`、`validation_report.json`、`summary.json` 和 agent transcript 复盘

### 3.2 本次明确不包含

- 不要求真的把 Label Studio 产品服务部署到公网
- 不要求验证 Label Studio Enterprise 的 Prompts 功能
- 不要求把 Label Studio 的业务漏洞质量当作这次交付物
- 不要求一次性覆盖全部类别 scanner

说明：

- 本次关注的是 `code-scan-agent` 如何对真实大项目完成在线扫描闭环
- `Label Studio` 在这里是“真实业务仓库样本”，不是本次要上线的服务本身

## 4. 已有持久化证据

### 4.1 真实项目离线闭环证据

仓库内已经存在三组与 Label Studio 相关的持久化 run：

- [`artifacts/runs/label-studio-real-baseline/summary.json`](../../artifacts/runs/label-studio-real-baseline/summary.json)
- [`artifacts/runs/label-studio-offline-smoke-local/run_state.json`](../../artifacts/runs/label-studio-offline-smoke-local/run_state.json)
- [`artifacts/runs/label-studio-offline-smoke-local2/summary.json`](../../artifacts/runs/label-studio-offline-smoke-local2/summary.json)

当前事实如下：

- `2026-03-29` 的 `label-studio-real-baseline`
  - `run_state.status=completed`
  - 但 `interface_count=1`
  - `interfaces.json` 只识别出测试文件 `label_studio/tests/test_api.py`
- `2026-03-29` 的 `label-studio-offline-smoke-local`
  - `run_state.status=failed`
  - `last_error=discovery validation requires regeneration before planning can start`
  - 说明 discovery 校验已开始阻断低质量结果
- `2026-03-29` 的 `label-studio-offline-smoke-local2`
  - `run_state.status=completed`
  - `interface_count=161`
  - `task_count=161`
  - `verified_finding_count=1`
  - `validation_report.recall_hint=0.3333`

结论：

- 真实项目的离线链路已经不再停留在“只能扫到测试文件”
- 但 discovery 召回率仍明显不够，距离“线上真实项目可依赖”还有差距

### 4.2 在线 provider 真实请求证据

仓库内已经存在多组在线 provider run：

- [`artifacts/runs/openai-live-check/run_state.json`](../../artifacts/runs/openai-live-check/run_state.json)
- [`artifacts/runs/openai-live-badkey/run_state.json`](../../artifacts/runs/openai-live-badkey/run_state.json)
- [`artifacts/runs/openai-live-check-after-fallback/run_state.json`](../../artifacts/runs/openai-live-check-after-fallback/run_state.json)
- [`artifacts/runs/openai-live-check-glm5-20260329/run_state.json`](../../artifacts/runs/openai-live-check-glm5-20260329/run_state.json)
- [`artifacts/runs/openai-live-check-glm5-20260329-r2/run_state.json`](../../artifacts/runs/openai-live-check-glm5-20260329-r2/run_state.json)

当前事实如下：

- `openai-live-check`
  - 失败信息：`openai response did not contain any text content`
- `openai-live-check-after-fallback`
  - 失败信息：`403` 配额类错误
  - 具体为 `AllocationQuota.FreeTierOnly`
- `openai-live-check-glm5-20260329`
  - 失败信息：`openai scanner decision is invalid: expected a sequence for list[str]`
- `openai-live-check-glm5-20260329-r2`
  - `run_state.status=completed`
  - `completed_task_count=3`
  - `verified_finding_count=2`

结论：

- 在线 provider 链路已经在小样本项目上被真实请求验证过
- 但它也已经暴露出三类典型线上问题：
  - 响应抽取脆弱
  - 结构化解析脆弱
  - 配额/账号状态脆弱

### 4.3 组合证据缺口

截至 `2026-03-30`，仓库中还没有找到“`/home/lb/source/label-studio` + 在线 provider + 完整 `scan/resume/verify`”同时成立的持久化 run。

也就是说，当前已经被分别证明的能力只有两段：

- 真实大项目离线可跑通
- 小项目在线 provider 可跑通

但“真实大项目 + 在线 provider”这条组合链路，还没有被 artifacts 正式证明。

## 5. 当前判定

针对“是否已经满足线上真实项目环境”的问题，当前判定是：

- `部分满足`

具体拆分如下：

- discovery 基线：`部分满足`
  - 对 Label Studio 已能识别真实 Django/DRF 路由与 handler
  - 但 `recall_hint=0.3333` 仍说明存在较大漏扫风险
- online provider 基线：`部分满足`
  - 已经具备真实请求成功样本
  - 但 provider 输出兼容性与配额稳定性还不够稳
- 线上组合闭环：`尚未满足`
  - 还没有真实 artifacts 证明大项目在线全链路稳定通过

因此，这份 spec 的核心任务不是“重新证明已有事实”，而是把组合验证、失败诊断和线上化优化收敛成明确步骤。

## 6. 标准执行方案

### 6.1 配置前提

必须满足以下条件：

- `llm.provider=openai`
- 已配置 `llm.api_key` 或导出 `OPENAI_API_KEY`
- 若使用兼容网关，只通过 `llm.base_url` 表达
- 初始建议：
  - `runtime.max_concurrency=1`
  - `runtime.max_retries=2`
  - `runtime.llm_timeout_seconds>=180`

配置契约以：

- [`configs/settings.example.yaml`](../../configs/settings.example.yaml)
- [`docs/specs/code-scan-openai-only-provider-spec.md`](./code-scan-openai-only-provider-spec.md)

为准。

### 6.2 推荐命令

推荐使用已有脚本驱动真实项目 smoke：

```bash
cd /home/lb/source/learn-claude-code/code-scan-agent
PYTHONPATH=src OPENAI_API_KEY=your-key python3 scripts/run_real_project_smoke.py \
  --project-root /home/lb/source/label-studio \
  --settings configs/settings.example.yaml \
  --categories authorization \
  --scan-id label-studio-online-prod-smoke-20260330
```

如果使用 OpenAI 兼容网关，应在本地未跟踪 settings 文件中填写 `llm.base_url`，而不是改 provider 名。

### 6.3 必查 artifacts

一次线上模拟运行后，至少要检查：

- `artifacts/runs/<scan_id>/run_state.json`
- `artifacts/runs/<scan_id>/events.jsonl`
- `artifacts/runs/<scan_id>/summary.json`
- `artifacts/runs/<scan_id>/validation_report.json`
- `artifacts/runs/<scan_id>/interfaces.json`
- `artifacts/runs/<scan_id>/tasks.json`
- `artifacts/runs/<scan_id>/agent_runs/index.jsonl`

诊断优先级如下：

1. 先看 `run_state.json`
2. 再看 `events.jsonl`
3. 然后看 `validation_report.json` 与 `summary.json`
4. 最后进入 `agent_runs/` 复盘具体 request / response transcript

## 7. 问题分析

### 7.1 Provider 输出兼容性仍然偏脆

持久化证据：

- `openai-live-check` 报 `openai response did not contain any text content`
- `openai-live-check-glm5-20260329` 报 `expected a sequence for list[str]`

说明当前问题不是“完全不能联网”，而是：

- 不同模型或兼容网关返回的文本块形态不完全一致
- 结构化字段可能出现单值、空值或轻微 schema 漂移
- 当前 scanner / verifier 的输出归一化与容错还不够稳

这类问题在真实大项目上会被放大，因为：

- Label Studio 离线基线已经有 `161` 个 task
- 一次 provider 解析异常，就可能中断整次 scan

### 7.2 Provider 配额与账号状态还没有前置闸门

持久化证据：

- `openai-live-check-after-fallback` 报 `AllocationQuota.FreeTierOnly`

这说明当前系统虽然能在失败后落盘，但还缺一个更适合线上运行的前置判断：

- 启动前没有做 provider 健康检查
- planning 后没有做任务规模与成本预估
- 运行前没有把“配额不足”转成更早、更明确的 fail-fast

如果直接把这条链路用于 Label Studio 这类大项目，用户可能在 discovery/planning 已完成后，才在 scanning 期间被配额问题打断。

### 7.3 真实项目 discovery 仍存在漏扫风险

持久化证据：

- `label-studio-offline-smoke-local2`
  - `interface_count=161`
  - `recall_hint=0.3333`

这说明当前对 Label Studio 的识别虽然已经从“测试文件伪接口”进化为“真实业务接口”，但仍不能视为全量覆盖。

线上真实项目环境下，这会带来两个问题：

- 即使在线 provider 跑通，结果也可能建立在不完整接口集合之上
- 如果漏掉高风险 API，最终“跑完”不等于“可用”

### 7.4 线上化验证还缺少组合级样本

截至 `2026-03-30`：

- 离线 Label Studio 真实项目闭环已经有基线
- 在线 provider 真实请求闭环已经有小样本成功案例
- 但两者组合后的持久化 run 还不存在

因此当前最大的缺口不是单点功能，而是：

- 缺少一个正式的、大项目在线 provider 回归样本

没有这条样本，就无法回答：

- 161 个 task 的真实在线耗时是否可接受
- provider 重试是否足以覆盖长链路波动
- `resume` 在中途 provider 失败后是否足够稳定

### 7.5 目标项目的生产语义需要纳入验证口径

Label Studio 自身文档也说明了它的生产环境差异：

- README 与 `docs/source/guide/start.md`
  - 默认是 SQLite，本地易启动
  - 生产建议使用 Docker Compose + PostgreSQL
- `docs/source/guide/security.md`
  - 生产应开启 `SSRF_PROTECTION_ENABLED=true`
  - 应限制端口、启用 HTTPS、收敛本地文件目录根
- 代码与文档里存在 Redis / RQ / ML backend / storage / webhook 信号

这意味着真实项目验证不应只盯着“普通 REST 路由数量”，还应确保扫描覆盖这些更接近生产风险面的模块：

- auth/token
- data import/export
- storage integration
- webhook / queue / worker
- ML backend / prompt interaction

## 8. 优化方案

### 8.1 P0：必须先做

- 为 provider 增加更稳的响应归一化
  - 允许从不同响应块中提取文本
  - 对 `list[str]`、单值字符串、空数组等场景做显式兼容或报错归类
- 增加在线 preflight
  - 在真正开始 `scanning` 前做一次最小 provider 健康检查
  - 若 key、base_url、模型、配额不可用，则在启动前或 planning 后立即失败
- 把 `agent_runs/` 作为线上验证强制产物
  - 没有 transcript 的在线 run 不视为有效验证
- 为真实项目在线 run 固定低风险默认值
  - `max_concurrency=1`
  - 限制首次只跑 `authorization`
  - 优先保证稳定性与可复盘性

### 8.2 P1：建议尽快补齐

- 增加大项目在线预算感知
  - 在 planning 后根据 `task_count` 给出预计调用次数与人工确认提示
  - 至少把“高成本运行”显式写入日志与 summary
- 增加可控的 canary 机制
  - 支持按 task 数量或任务选择器做小批量在线试跑
  - 先验证前 `N` 个 task，再决定是否跑全量
- 提升 `resume` 的 provider 失败恢复体验
  - 区分网络波动、配额问题、schema 解析问题
  - 恢复时避免重复扫过已成功 task

### 8.3 P1：继续提升真实项目覆盖率

- 继续优化 Django `include(...)` 展开
- 继续优化 DRF router / class-based view handler 绑定
- 在 validator 中提高对“路由信号数量远大于接口数量”的惩罚
- 把 Label Studio 中更接近生产风险面的模块纳入抽样重点

### 8.4 P2：达到长期线上化要求

- 在 `summary.json` 中增加更直接的 LLM 运行指标
  - 成功调用数
  - 失败调用数
  - provider 错误分类
- 支持在线 run 的阶段性报告
  - canary 阶段
  - full scan 阶段
  - verify 阶段
- 为真实项目回归建立稳定 scan id 命名规范
  - `label-studio-online-<provider>-<yyyymmdd>-rN`

## 9. 验收标准

满足以下条件后，才可以认为“基于在线 LLM provider 完整跑通本地 `/home/lb/source/label-studio`”：

- 存在新的组合级 run：
  - 项目根为 `/home/lb/source/label-studio`
  - provider 为真实在线 `openai`
- `run_state.json` 最终为：
  - `status=completed`
  - `current_phase=completed`
- `summary.json` 至少满足：
  - `interface_count` 不显著回退，目标不低于离线基线的主要量级
  - `task_count` 与 `interface_count` 基本一致
  - 失败不是由 provider 初始化、配额或 schema 解析导致
- `validation_report.json` 不得退化为测试文件主导
- `agent_runs/index.jsonl` 存在，且至少记录一次真实 LLM 调用
- 若 run 失败，必须能通过落盘日志在 10 分钟内判断失败归因属于以下哪一类：
  - provider 配置问题
  - provider 配额问题
  - provider schema 问题
  - discovery 质量问题
  - scanner / verifier 业务问题

## 10. 最终结论

基于 `2026-03-29` 到 `2026-03-30` 的持久化证据，当前最准确的结论是：

- `code-scan-agent` 已经具备“真实项目离线闭环”能力
- 也已经具备“小样本在线 provider 真实调用”能力
- 但还没有正式完成“真实大项目 + 在线 provider”的组合级闭环证明

因此，当前最合理的下一步不是直接宣称可线上使用，而是：

1. 先补 provider 归一化与 preflight
2. 再跑一次 Label Studio 在线 canary / full run
3. 用新的 artifacts 取代目前“分段成立、组合未证”的状态
