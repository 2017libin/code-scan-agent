# 测试清单与覆盖面

返回：[测试导航](./README.md) | [测试指南入口](../code-scan-tests-guide.md) | [手工验证](./manual-validation.md)

这篇专门回答“每个测试文件在保护什么”，不展开命令细节和手工验证步骤。

## 1. 测试目录概览

`tests/` 目录目前可以分成三类内容：

- `tests/fixtures/apps/fastapi_auth_demo/`
  - 供测试使用的 FastAPI 示例应用
  - 里面有 3 个接口：
    - `GET /health`
    - `GET /api/users/{user_id}`
    - `POST /api/users/{user_id}/roles`
  - 后两个接口带有 `Depends(require_user)`，会被当作“带鉴权线索的接口”
- `tests/unit/`
  - 验证单个模块或单个阶段的行为是否符合预期
- `tests/integration/`
  - 验证 `scan -> resume -> verify` 整条 CLI 流水线能否闭环运行

下面这几个 `__init__.py` 文件只是包标记，没有实际测试逻辑：

- `tests/__init__.py`
- `tests/unit/__init__.py`
- `tests/integration/__init__.py`

## 2. 各测试脚本分别验证什么

### `tests/unit/test_code_scan_config.py`

这个脚本验证配置加载层：

- `Settings.from_dict()` 会把用户传入的覆盖项和默认值正确合并
- `resolve_settings_path()` 会优先选择 `configs/settings.yaml`，找不到时退回 `configs/settings.example.yaml`
- `Settings.from_file()` 能正确读取 YAML 中的 `llm`、`runtime`、`scan` 配置

它主要保证“配置能不能被稳定读出来”，对应手工验证见 [`manual-validation.md`](./manual-validation.md) 的“配置加载验证”。

### `tests/unit/test_code_scan_discovery.py`

这个脚本覆盖发现阶段的核心能力：

- `ArchitectureAnalyzer` 能识别 fixture 应用是 `python + fastapi + decorator route`
- `DiscoveryScriptResolver` 能优先选中内置脚本 `scripts/discover_interfaces.py`
- `DiscoveryRunner` 能实际执行发现脚本，并从 fixture 中提取出 3 个接口
- `DiscoveryValidator` 能区分“接口发现结果完整”和“接口发现结果缺失”

它主要回答“发现阶段能不能找对脚本、跑出接口、校验结果”。

### `tests/unit/test_code_scan_planning.py`

这个脚本覆盖从接口到任务、再到任务事实的衔接过程：

- `TaskBuilder` 会把 3 个接口转换成 3 个扫描任务
- `TaskManager` 在任务状态变化时会刷新 `tasks.json`，并把事件写进 `events.jsonl`
- `CheckerRunner` 会对受保护接口提取调用图和鉴权事实

它主要验证“计划阶段和事实提取阶段是否把上下游连接起来了”。

### `tests/unit/test_code_scan_models.py`

这个脚本验证核心数据模型的约束是否正确：

- `ScanTask.from_dict()` 会把 HTTP 方法标准化成大写，并对重复类别去重
- `TaskFacts` 做字典往返转换时，`EvidenceRef` 和 `CodeSpan` 等嵌套结构不会丢
- `CodeSpan` 会拒绝非法区间，例如 `start_line > end_line`
- `ScanRunState` 会拒绝未知阶段名

它的价值是保证 JSON 工件和内存对象之间的协议稳定。

### `tests/unit/test_code_scan_storage.py`

这个脚本验证产物存储层：

- `ArtifactStore` 能创建 `artifacts/runs/<scan_id>/`，并自动准备 `agent_runs/`、`logs/` 等子目录
- `write_json()` / `append_jsonl()` 能正确写入 JSON 和 JSONL
- `write_jsonl()` 在重写已有文件时不会把旧内容残留在结果中

它主要保证“工件目录和文件写入行为稳定”。

### `tests/unit/test_code_scan_providers.py`

这个脚本验证 OpenAI-only Provider 的选择逻辑和结构化解析逻辑。它不走真实网络，而是通过 fake client 模拟 SDK 行为。

覆盖内容包括：

- `provider=mock`、`provider=anthropic`、`provider=dashscope` 时会在启动期直接失败
- 当 `provider=openai` 但没有 `OPENAI_API_KEY` 且 `llm.api_key` 为空时，会直接抛 `ProviderError`
- 如果环境变量里有 API Key，OpenAI Provider 会把 `api_key` 和 `base_url` 正确传给 SDK 客户端
- OpenAI Provider 能解析结构化 `json_schema` 响应
- OpenAI Provider 会在 JSON 非法或 schema 不合法时抛出 `ProviderError`

它主要验证“Provider 选择是否正确、启动期失败是否及时、结构化解析是否健壮”。

### `tests/unit/test_code_scan_cli.py`

这个脚本是 CLI 和 `App` 外层骨架的核心测试，覆盖面比较广：

- `normalise_categories()` 支持 CSV 输入，并会去重
- `parse_args()` 能正确解析 `scan` 命令参数
- `App.scan()` 能在 fake OpenAI SDK 注入下完成一次端到端扫描，并生成完整工件链
- `main()` 会输出 JSON 格式结果
- `resume()` 能从“扫描阶段之后、聚合和验证之前”的状态继续跑完尾部流程
- `verify()` 能根据 `findings.candidates.json` 重建 `findings.final.jsonl`
- 当 `provider=openai` 但缺失凭据时，启动会及时失败

它主要验证“CLI 能不能真正驱动应用完成扫描、恢复和复核”。

### `tests/integration/test_scan_pipeline.py`

这个脚本是当前最完整的集成测试。它直接通过子进程调用 CLI，按真实命令行路径依次执行：

1. `scan`
2. 人工回退 `run_state.json`、`tasks.json` 和部分产物
3. `resume`
4. 清空 `findings.final.jsonl`
5. `verify`

它验证的是：

- CLI 的 JSON 输出能被外部调用方消费
- 运行目录下的关键产物都能落盘
- `resume` 能恢复尾部阶段
- `verify` 能重新产出最终发现
- `events.jsonl` 中能看到 `verifying` 和 `completed` 阶段事件

## 3. 测试脚本和功能点的对应关系

| 功能点 | 主要测试脚本 |
| --- | --- |
| 配置默认值、YAML 加载、配置文件优先级 | `tests/unit/test_code_scan_config.py` |
| 项目架构识别、接口发现脚本选择、接口校验 | `tests/unit/test_code_scan_discovery.py` |
| 任务生成、任务状态变更、事实提取 | `tests/unit/test_code_scan_planning.py` |
| 数据模型规范、字段标准化、非法值拦截 | `tests/unit/test_code_scan_models.py` |
| 工件目录、JSON/JSONL 写入与重写 | `tests/unit/test_code_scan_storage.py` |
| Provider 选择、启动期失败、结构化输出解析 | `tests/unit/test_code_scan_providers.py` |
| CLI 参数解析、`scan/resume/verify` 骨架能力 | `tests/unit/test_code_scan_cli.py` |
| 真实命令行闭环与恢复流程 | `tests/integration/test_scan_pipeline.py` |

## 4. 什么时候看哪一篇

- 想手工对照产物排查：
  [`manual-validation.md`](./manual-validation.md)
- 想先理解测试命令：
  [`python-test-quickstart.md`](./python-test-quickstart.md)
- 想看常见报错和速查：
  [`python-test-faq.md`](./python-test-faq.md)
