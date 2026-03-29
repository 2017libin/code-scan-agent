# Code Scan OpenAI-Only Provider Spec

## 1. 文档目的

本文档用于固化 `code-scan-agent` 的 OpenAI-only provider 运行时设计、测试策略和验收口径。

当前目标已经从“新增一个 OpenAI provider”收敛为：

- 运行时只允许 `provider: openai`
- 不再保留 `mock` / `anthropic` / `dashscope` provider 名
- 缺 key、缺 SDK、client 初始化失败时在装配阶段立即失败
- 默认离线回归测试使用 fake OpenAI SDK
- 额外提供一个显式开启的真实在线 smoke test

## 2. 文档元信息

| 字段 | 值 |
|---|---|
| 项目名 | `code-scan-agent` |
| 目标能力 | `OpenAI-only provider runtime` |
| 当前状态 | `implemented` |
| 最后更新 | `2026-03-29` |
| 当前负责人 | `Codex` |
| 主要依据 | `code-scan-agent/docs/specs/code-scan-v1-spec.md` |
| 补充依据 | `code-scan-agent/docs/code-scan-implementation-details.md` |

## 3. 目标与非目标

### 3.1 本次已实现

- `llm.provider` 仅支持 `openai`
- `provider: mock`、`provider: anthropic`、`provider: dashscope` 都视为无效配置
- 当 `openai` 缺少 API Key、缺少 SDK、client 初始化失败时，应用在装配阶段直接失败
- 保留 `OpenAIDecisionProvider` 的结构化输出、schema 校验和 chat fallback
- `App` 和 CLI 继续复用 `ProviderError -> SettingsError -> exit(2)` 错误链路
- README、示例配置、测试说明和测试用例已同步改为 OpenAI-only 语义
- 默认测试成功路径通过 fake OpenAI SDK 完成
- 新增一个 gated 的真实在线 smoke test，用于验证真实请求链路

### 3.2 本次明确不做

- 不新增新的 provider 抽象层
- 不保留任何离线 provider
- 不保留 `dashscope` 作为 provider 名别名；若使用兼容网关，只通过 `provider: openai` + `base_url` 表达
- 不把真实在线请求测试设为默认 CI 前置条件
- 不在本次实现中引入额外 OpenAI tools 能力

## 4. 运行时契约

### 4.1 Provider 矩阵

| 配置值 | 结果 |
|---|---|
| `openai` | 允许装配 |
| `mock` | 启动失败 |
| `anthropic` | 启动失败 |
| `dashscope` | 启动失败 |
| 其他任意值 | 启动失败 |

建议错误文案如下：

- `llm.provider=mock has been removed; only openai is supported`
- `llm.provider=anthropic has been removed; only openai is supported`
- `llm.provider=dashscope has been removed; use provider=openai with llm.base_url`
- `unsupported llm.provider: <value>; only openai is supported`

### 4.2 失败时机

以下情况都必须在 `App.from_settings_path()` 装配阶段终止：

1. `llm.provider != openai`
2. `llm.api_key` 为空且 `OPENAI_API_KEY` 为空
3. `openai` SDK 不可导入
4. `openai.OpenAI(...)` 初始化失败

对应行为：

- `build_decision_provider()` 抛 `ProviderError`
- `App.from_settings_path()` 转成 `SettingsError`
- CLI 输出 `configuration error: ...`
- CLI 以状态码 `2` 退出
- 不创建新的运行目录，不进入 discovery / planning / scanning 阶段

### 4.3 成功路径

保留以下设计：

- 使用官方 `openai` Python SDK
- 首选 `Responses API`
- 在必要时保留 `chat.completions` fallback
- scanner 与 verifier 都走结构化 JSON 输出
- 本地继续执行 `ScannerDecision.from_dict()` / `VerifierDecision.from_dict()` 二次校验

## 5. 配置约定

目标配置示例如下：

```yaml
llm:
  provider: openai
  model: glm-5
  verifier_model: glm-5
  api_key:
  base_url:
  temperature: 0.1
```

规则如下：

- `provider` 必须为 `openai`
- `api_key` 优先读取显式配置
- 若 `api_key` 为空，则读取 `OPENAI_API_KEY`
- `base_url` 可选；为空时使用 SDK 默认地址
- 若使用兼容网关，只通过 `base_url` 表达，不再使用额外 provider 名

## 6. 代码落点

本次实现已落在以下位置：

- [providers.py](../../src/code_scan_agent/agents/providers.py)
  - 删除 `MockDecisionProvider`
  - 删除 `AnthropicDecisionProvider`
  - 删除所有 provider fallback 逻辑
  - `build_decision_provider()` 仅支持 `openai`
- [__init__.py](../../src/code_scan_agent/agents/__init__.py)
  - 删除 `MockDecisionProvider` / `AnthropicDecisionProvider` 导出
- [config.py](../../src/code_scan_agent/config.py)
  - 默认 provider 改为 `openai`
  - 默认 model / verifier_model 改为 `glm-5`
- [pyproject.toml](../../pyproject.toml)
  - 删除 `anthropic` optional dependency
  - 保留 `openai`
- [settings.example.yaml](../../configs/settings.example.yaml)
  - 更新为 OpenAI-only 示例配置

## 7. 测试策略

### 7.1 默认离线成功路径

默认自动化测试不依赖真实网络，成功路径通过 fake OpenAI SDK 提供：

- 单元测试通过 `patch.dict(sys.modules, {"openai": fake_module})` 注入 fake SDK
- CLI / 集成测试通过 `tests/fake_modules/openai.py` 加入 `PYTHONPATH`
- 使用 dummy `OPENAI_API_KEY` 或 `llm.api_key` 通过启动前配置校验

注意：

- 这只是测试注入，不属于生产代码 fallback
- 默认 `unit` / `integration` 测试应保持可离线执行

### 7.2 默认回归覆盖

当前默认测试集需要覆盖：

- `provider=mock` / `anthropic` / `dashscope` 时抛 `ProviderError`
- `provider=openai` 且无 key 时抛 `ProviderError`
- `provider=openai` 且 SDK 缺失时抛 `ProviderError`
- 显式 `api_key` 优先于环境变量
- `base_url` 能正确传给 SDK client
- OpenAI 结构化输出解析测试
- Responses -> chat fallback 测试
- CLI 在缺 key 时以状态码 `2` 退出
- 失败时不产生目标 run 目录
- CLI / 集成测试的 `scan -> resume -> verify` 闭环在 fake SDK 下通过

### 7.3 可选在线 smoke test

为了补充真实请求验证，仓库额外保留一个 gated 在线 smoke test：

- 文件： [test_code_scan_providers.py](../../tests/unit/test_code_scan_providers.py)
- 用例： `OnlineProviderValidationTests.test_openai_online_verifier_smoke_request`

启用条件采用两条路径：

- 显式路径：`CODE_SCAN_RUN_ONLINE_PROVIDER_VALIDATION=1` 且 `OPENAI_API_KEY` 已配置
- 本地配置路径：仓库内 `configs/settings.yaml` 存在可用 LLM 配置，且至少包含 `api_key`

可选环境变量：

- `CODE_SCAN_OPENAI_BASE_URL`
- `CODE_SCAN_OPENAI_MODEL`
- `CODE_SCAN_OPENAI_VERIFIER_MODEL`

设计约束：

- 默认跳过，不进入普通离线回归链路
- 仅发起 1 次最小 verifier 请求
- 目标是验证“真实 SDK + 真实网络 + 真实结构化输出链路”
- 不做大量调用，不依赖完整 `scan -> resume -> verify` 在线闭环
- 在线请求应设置有界超时，并关闭额外重试，避免把整套测试无限拖长
- 若本地测试配置仍使用 legacy `provider: dashscope`，测试层可在不改变生产约束的前提下，将其规范化为 `provider: openai` + `base_url` 后执行在线 smoke request

在线 smoke test 通过后，至少说明以下链路可用：

- `build_decision_provider()` 能使用真实 SDK 完成装配
- `OpenAIDecisionProvider.build_verifier_decision()` 能发起真实请求
- Responses / schema / 本地 `VerifierDecision.from_dict()` 校验链路可正常工作

## 8. 验收标准

实现完成后，必须满足以下条件：

- 代码中不再存在 `MockDecisionProvider`
- 代码中不再存在 `AnthropicDecisionProvider`
- `build_decision_provider()` 仅支持 `openai`
- 所有 provider fallback 逻辑被删除
- `provider: mock`、`provider: anthropic`、`provider: dashscope` 都会在启动期失败
- `provider: openai` 且缺 key 时，CLI 退出码为 `2`
- `provider: openai` 且 SDK 缺失时，CLI 退出码为 `2`
- OpenAI 成功路径测试能够在本地通过 fake SDK 完成
- gated 在线 smoke test 可以在提供真实凭据时发起 1 次真实请求并完成结构化校验
- README、示例配置和测试说明不再声明离线 `mock` 能力

## 9. 迁移影响

这是一次明确的破坏性变更：

- 所有现有 `provider: mock` 配置都必须迁移到 `provider: openai`
- 所有现有 `provider: anthropic` 配置都必须迁移到 `provider: openai`
- 所有现有 `provider: dashscope` 配置都必须改为 `provider: openai` 并把兼容网关地址放入 `base_url`
- 所有依赖“无 key 也能离线跑通”的用法都会失效

对使用者来说，新的规则是：

- 本地真实运行时，必须准备 OpenAI 配置
- 本地默认测试成功路径时，使用 fake OpenAI SDK 即可
- 若要验证真实网络链路，显式启用 gated 在线 smoke test

## 10. 文件命名

为了让 spec 名称与内容保持一致，文件名使用：

- `code-scan-openai-only-provider-spec.md`

该命名强调本次目标不是“新增一个 OpenAI provider”，而是“把整个 provider 运行时收敛成仅保留 OpenAI 的单一模式”。
