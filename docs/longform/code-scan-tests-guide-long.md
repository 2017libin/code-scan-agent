# code-scan-agent/tests 测试脚本说明与手工验证指南

> 这是 `docs/longform/` 下的长文参考文件，仅供人类补查细节，不供 agent 直接整篇读取。agent 必须先从入口页开始，只能按需局部查阅本文件。

返回：[文档导航](./README.md) | [测试导航](./testing/README.md) | [测试基础入门](./python-testing-basics-for-code-scan.md)

本文档说明 `code-scan-agent/tests/` 目录下各个测试脚本分别验证什么功能，并给出一套可复用的手工验证方法，方便在修改代码后快速确认某个功能是否仍然正常。

## 1. 测试目录概览

`tests/` 目录目前可以分成三类内容：

- `tests/fixtures/apps/fastapi_auth_demo/`
  - 供测试使用的 FastAPI 示例应用。
  - 里面有 3 个接口：
    - `GET /health`
    - `GET /api/users/{user_id}`
    - `POST /api/users/{user_id}/roles`
  - 后两个接口带有 `Depends(require_user)`，因此会被当作“带鉴权线索的接口”。

- `tests/unit/`
  - 验证单个模块或单个阶段的行为是否符合预期。

- `tests/integration/`
  - 验证 `scan -> resume -> verify` 整条 CLI 流水线能否闭环运行。

下面这几个 `__init__.py` 文件只是包标记，没有实际测试逻辑：

- `tests/__init__.py`
- `tests/unit/__init__.py`
- `tests/integration/__init__.py`

## 2. 如何运行测试

以下命令默认都在 `code-scan-agent/` 目录执行：

```bash
cd /home/lb/source/learn-claude-code/code-scan-agent
```

运行全部单元测试：

```bash
python3 -m unittest discover -s tests/unit -q
```

运行全部 `pytest` 测试：

```bash
python3 -m pytest tests/unit tests/integration -q --capture=no
```

只运行某一个测试脚本：

```bash
python3 -m pytest tests/unit/test_code_scan_discovery.py -q
```

只运行某一类场景，例如 `resume`：

```bash
python3 -m pytest tests/unit/test_code_scan_cli.py -q -k resume
```

如果要手工运行 CLI，请带上 `PYTHONPATH=src`：

```bash
PYTHONPATH=src python3 -m code_scan_agent.cli scan --help
```

自动化测试里的成功路径不会访问真实网络；`tests/unit/test_code_scan_cli.py` 和 `tests/integration/test_scan_pipeline.py` 会注入 `tests/fake_modules/openai.py` 作为 fake OpenAI SDK。

## 3. 各测试脚本分别验证什么

### 3.1 `tests/unit/test_code_scan_config.py`

这个脚本验证配置加载层：

- `Settings.from_dict()` 会把用户传入的覆盖项和默认值正确合并。
- `resolve_settings_path()` 会优先选择 `configs/settings.yaml`，找不到时再退回 `configs/settings.example.yaml`。
- `Settings.from_file()` 能正确读取 YAML 中的 `llm`、`runtime`、`scan` 配置。

它主要保证“配置能不能被稳定读出来”，对应手工验证见“5.1 配置加载验证”。

### 3.2 `tests/unit/test_code_scan_discovery.py`

这个脚本覆盖发现阶段的核心能力：

- `ArchitectureAnalyzer` 能识别 fixture 应用是 `python + fastapi + decorator route`，并定位到 `app/main.py`。
- `DiscoveryScriptResolver` 能优先选中内置脚本 `scripts/discover_interfaces.py`。
- `DiscoveryRunner` 能实际执行发现脚本，并从 fixture 中提取出 3 个接口。
- `DiscoveryValidator` 能区分“接口发现结果完整”和“接口发现结果缺失”两种情况。

它主要回答“发现阶段能不能找对脚本、跑出接口、校验结果”，对应手工验证见“5.2 发现阶段验证”。

### 3.3 `tests/unit/test_code_scan_planning.py`

这个脚本覆盖从接口到任务、再到任务事实的衔接过程：

- `TaskBuilder` 会把 3 个接口转换成 3 个扫描任务。
- `TaskManager` 在任务状态变化时会刷新 `tasks.json`，并把事件写进 `events.jsonl`。
- `CheckerRunner` 会对受保护接口提取调用图和鉴权事实，例如：
  - 入口函数是 `read_user`
  - 鉴权依赖里包含 `require_user`
  - `principal_source` 为 `dependency:require_user->current_user`
  - 客户端可控 ID 来源里包含 `user_id`

它主要验证“计划阶段和事实提取阶段是否把上下游连接起来了”，对应手工验证见“5.3 任务规划与状态流转验证”。

### 3.4 `tests/unit/test_code_scan_models.py`

这个脚本验证核心数据模型的约束是否正确：

- `ScanTask.from_dict()` 会把 HTTP 方法标准化成大写，并对重复类别去重。
- `TaskFacts` 做字典往返转换时，`EvidenceRef` 和 `CodeSpan` 等嵌套结构不会丢。
- `CodeSpan` 会拒绝非法区间，例如 `start_line > end_line`。
- `ScanRunState` 会拒绝未知阶段名。

它的价值是保证 JSON 工件和内存对象之间的协议稳定，对应手工验证见“5.6 低层模型与存储验证”。

### 3.5 `tests/unit/test_code_scan_storage.py`

这个脚本验证产物存储层：

- `ArtifactStore` 能创建 `artifacts/runs/<scan_id>/`，并自动准备 `agent_runs/`、`logs/` 等子目录。
- `write_json()` / `append_jsonl()` 能正确写入 JSON 和 JSONL。
- `write_jsonl()` 在重写已有文件时不会把旧内容残留在结果中。

它主要保证“工件目录和文件写入行为稳定”，对应手工验证见“5.6 低层模型与存储验证”。

### 3.6 `tests/unit/test_code_scan_providers.py`

这个脚本验证 OpenAI-only Provider 的选择逻辑和结构化解析逻辑。它不走真实网络，而是通过 fake client 模拟 SDK 行为。

覆盖内容包括：

- `provider=mock`、`provider=anthropic`、`provider=dashscope` 时会在启动期直接失败。
- 当 `provider=openai` 但没有 `OPENAI_API_KEY` 且 `llm.api_key` 为空时，会直接抛 `ProviderError`。
- 如果环境变量里有 API Key，OpenAI Provider 会把 `api_key` 和 `base_url` 正确传给 SDK 客户端。
- OpenAI Provider 能解析结构化 `json_schema` 响应。
- OpenAI Provider 会在 JSON 非法或 schema 不合法时抛出 `ProviderError`。

它主要验证“Provider 选择是否正确、启动期失败是否及时、模型输出的结构化解析是否健壮”，对应手工验证见“5.5 Provider 选择与启动期失败验证”。

### 3.7 `tests/unit/test_code_scan_cli.py`

这个脚本是 CLI 和 `App` 外层骨架的核心测试，覆盖面比较广：

- `normalise_categories()` 支持 CSV 输入，并会去重。
- `parse_args()` 能正确解析 `scan` 命令参数。
- `App.scan()` 能在 fake OpenAI SDK 注入下完成一次端到端扫描，并生成完整工件链：
  - `architecture_profile.json`
  - `interfaces.json`
  - `script_match.json`
  - `validation_report.json`
  - `tasks.json`
  - `task_facts.jsonl`
  - `findings.raw.jsonl`
  - `findings.candidates.json`
  - `findings.final.jsonl`
  - `run_state.json`
  - `summary.json`
- `main()` 会输出 JSON 格式结果。
- `resume()` 能从“扫描阶段之后、聚合和验证之前”的状态继续跑完尾部流程。
- `verify()` 能根据 `findings.candidates.json` 重建 `findings.final.jsonl`。
- 当 `provider=openai` 但缺失凭据时，`App.from_settings_path()` 会抛 `SettingsError`。
- 当 CLI 缺失 OpenAI 凭据时，会输出 `configuration error: ...` 并以状态码 `2` 退出。

它主要验证“CLI 能不能真正驱动应用完成扫描、恢复和复核”，对应手工验证见“5.4 CLI 闭环验证”和“5.5 Provider 选择与启动期失败验证”。

### 3.8 `tests/integration/test_scan_pipeline.py`

这个脚本是当前最完整的集成测试。它直接通过子进程调用 CLI，按真实命令行路径依次执行：

1. `scan`
2. 人工回退 `run_state.json`、`tasks.json` 和部分产物
3. `resume`
4. 清空 `findings.final.jsonl`
5. `verify`

它验证的是：

- CLI 的 JSON 输出能被外部调用方消费。
- 运行目录下的关键产物都能落盘。
- `resume` 能恢复尾部阶段。
- `verify` 能重新产出最终发现。
- `events.jsonl` 中能看到 `verifying` 和 `completed` 阶段事件。

它是“最接近真实使用姿势”的回归测试，对应手工验证见“5.4 CLI 闭环验证”。

## 4. 测试脚本和功能点的对应关系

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

## 5. 如何手工验证某个功能

下面给的是一组推荐的手工验证步骤。它们尽量复用测试里的 fixture 和断言，这样手工验证结果能和自动化测试保持一致。

### 5.1 配置加载验证

目标：验证配置文件优先级、YAML 读取、默认值补齐。

推荐做法：

1. 进入 `code-scan-agent/` 目录。
2. 准备一个临时 Python 片段，直接调用配置模块。

```bash
PYTHONPATH=src python3 - <<'PY'
from pathlib import Path
from code_scan_agent.config import resolve_settings_path, Settings

root = Path(".")
resolved = resolve_settings_path(root_dir=root)
settings = Settings.from_file(resolved)

print("resolved:", resolved)
print("provider:", settings.llm.provider)
print("model:", settings.llm.model)
print("default_categories:", settings.scan.default_categories)
PY
```

预期结果：

- 如果同时存在 `configs/settings.yaml` 和 `configs/settings.example.yaml`，输出路径应优先指向前者。
- 如果 YAML 中只覆盖了部分字段，其余字段仍应保留默认值。

如果你想专门验证“本地配置优先级”，最简单的方式是让两个文件里的 `provider` 写成不同值，然后看 `resolved` 和 `provider` 输出是否符合预期。

### 5.2 发现阶段验证

目标：验证架构识别、脚本匹配、接口提取、发现结果校验。

先执行一次手工扫描：

```bash
PYTHONPATH=src OPENAI_API_KEY=your-key python3 -m code_scan_agent.cli scan \
  --project-root tests/fixtures/apps/fastapi_auth_demo \
  --categories authorization \
  --scan-id manual-fastapi-auth
```

重点检查以下文件：

- `artifacts/runs/manual-fastapi-auth/architecture_profile.json`
  - 预期包含 `python`、`fastapi`、`decorator`、`app/main.py`。
- `artifacts/runs/manual-fastapi-auth/script_match.json`
  - 预期 `source` 为 `scripts`，脚本路径指向 `scripts/discover_interfaces.py`。
- `artifacts/runs/manual-fastapi-auth/interfaces.json`
  - 预期有 3 个接口。
  - `GET /health` 不带鉴权线索。
  - `GET /api/users/{user_id}` 和 `POST /api/users/{user_id}/roles` 的 `auth_hint` 应包含 `Depends`。
- `artifacts/runs/manual-fastapi-auth/validation_report.json`
  - 预期 `needs_regeneration` 为 `false`。

如果你只想单独跑发现脚本，也可以直接执行：

```bash
python3 scripts/discover_interfaces.py \
  --project-root tests/fixtures/apps/fastapi_auth_demo \
  --interfaces /tmp/manual-interfaces.json
```

预期 `/tmp/manual-interfaces.json` 中仍然是 3 个接口。

### 5.3 任务规划与状态流转验证

目标：验证 `interfaces.json -> tasks.json -> task_facts.jsonl -> events.jsonl` 的衔接是否正确。

复用上一步生成的 `manual-fastapi-auth` 运行目录，重点检查：

- `artifacts/runs/manual-fastapi-auth/tasks.json`
  - 预期有 3 个任务。
  - `task_id` 依次是 `task-0001`、`task-0002`、`task-0003`。
  - 每个任务的 `requested_categories` 都包含 `authorization`。
- `artifacts/runs/manual-fastapi-auth/task_facts.jsonl`
  - 预期有 3 行。
  - 对应 `/api/users/{user_id}` 的任务里，`facts.auth.auth_middleware` 应包含 `require_user`。
- `artifacts/runs/manual-fastapi-auth/events.jsonl`
  - 预期能看到 `task_started`、`task_facts_ready`、`task_completed` 等事件。

如果你要专门验证某个受保护接口的事实提取，可以在命令行里直接检索：

```bash
python3 - <<'PY'
import json
from pathlib import Path

path = Path("artifacts/runs/manual-fastapi-auth/task_facts.jsonl")
for line in path.read_text(encoding="utf-8").splitlines():
    if not line.strip():
        continue
    item = json.loads(line)
    if item.get("facts", {}).get("callgraph", {}).get("entry_function") == "read_user":
        print(json.dumps(item, ensure_ascii=False, indent=2))
PY
```

预期输出里至少能看到：

- `entry_function: "read_user"`
- `auth_middleware` 中包含 `require_user`
- `client_id_sources` 中包含 `user_id`

### 5.4 CLI 闭环验证

目标：验证 `scan`、`resume`、`verify` 三个 CLI 子命令是否能按设计工作。

#### 5.4.1 验证 `scan`

执行：

```bash
PYTHONPATH=src OPENAI_API_KEY=your-key python3 -m code_scan_agent.cli scan \
  --project-root tests/fixtures/apps/fastapi_auth_demo \
  --categories authorization \
  --scan-id manual-fastapi-auth
```

预期标准输出是 JSON，并且至少包含：

- `status: "completed"`
- `scan_id: "manual-fastapi-auth"`
- `output_dir: ".../artifacts/runs/manual-fastapi-auth"`

同时检查 `summary.json`：

- `interface_count` 预期为 `3`
- `task_count` 预期为 `3`
- `candidate_finding_count` 预期为 `2`
- `verified_finding_count` 预期为 `2`

#### 5.4.2 验证 `resume`

`resume` 最有价值的验证方式，不是对一个已经完成的任务再次执行，而是模拟“已经做完规划和事实提取，但尾部阶段还没完成”的中断现场。下面这段脚本基本复用了集成测试中的回退逻辑：

```bash
PYTHONPATH=src python3 - <<'PY'
import json
from pathlib import Path

run_dir = Path("artifacts/runs/manual-fastapi-auth")

tasks = json.loads((run_dir / "tasks.json").read_text(encoding="utf-8"))
for task in tasks:
    task["status"] = "facts_ready"
    task["completed_scanners"] = []
    task["completed_at"] = None
    task["updated_at"] = None
    task["last_error"] = None
(run_dir / "tasks.json").write_text(json.dumps(tasks, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

(run_dir / "findings.raw.jsonl").write_text("", encoding="utf-8")
(run_dir / "findings.final.jsonl").write_text("", encoding="utf-8")
(run_dir / "findings.candidates.json").write_text("[]\n", encoding="utf-8")

run_state = json.loads((run_dir / "run_state.json").read_text(encoding="utf-8"))
run_state["status"] = "scanning"
run_state["current_phase"] = "scanning"
run_state["completed_phases"] = ["created", "discovering", "planning"]
run_state["last_successful_checkpoint"] = "task_facts.jsonl"
run_state["finished_at"] = None
run_state["last_error"] = None
(run_dir / "run_state.json").write_text(
    json.dumps(run_state, ensure_ascii=False, indent=2) + "\n",
    encoding="utf-8",
)
PY
```

然后执行：

```bash
PYTHONPATH=src OPENAI_API_KEY=your-key python3 -m code_scan_agent.cli resume --scan-id manual-fastapi-auth
```

预期结果：

- 命令返回 `status: "completed"`。
- `findings.final.jsonl` 再次出现 2 条结果。
- `summary.json` 的 `status` 回到 `completed`。

#### 5.4.3 验证 `verify`

先清空最终发现文件：

```bash
python3 - <<'PY'
from pathlib import Path
Path("artifacts/runs/manual-fastapi-auth/findings.final.jsonl").write_text("", encoding="utf-8")
PY
```

再执行：

```bash
PYTHONPATH=src OPENAI_API_KEY=your-key python3 -m code_scan_agent.cli verify --scan-id manual-fastapi-auth
```

预期结果：

- `findings.final.jsonl` 被重新写回，并且有 2 条结果。
- `events.jsonl` 中能看到 `verifying` 和 `completed` 阶段事件。

### 5.5 Provider 选择与启动期失败验证

目标：验证 Provider 的选择逻辑、OpenAI 配置要求和启动期失败行为。

#### 5.5.1 验证没有 API Key 时直接失败

```bash
PYTHONPATH=src python3 - <<'PY'
import os
from code_scan_agent.agents.providers import build_decision_provider
from code_scan_agent.config import LlmSettings

os.environ.pop("OPENAI_API_KEY", None)
try:
    build_decision_provider(
        LlmSettings(
            provider="openai",
            model="glm-5",
            verifier_model="glm-5",
            base_url="https://dashscope.aliyuncs.com/compatible-mode/v1",
        )
    )
except Exception as exc:
    print(type(exc).__name__, str(exc))
PY
```

预期结果应包含：

- `ProviderError`
- `openai provider requires llm.api_key or OPENAI_API_KEY`

#### 5.5.2 验证真实 Provider 配置链路

如果你已经安装了对应 extra，并且环境变量里存在真实 API Key，可以继续验证：

- `python3 -m pip install -e '.[openai]'`

然后再次构造 `LlmSettings(provider="openai", ...)`，预期返回的 provider 类型是 `OpenAIDecisionProvider`。

这一层的“结构化解析”在测试里是通过 fake client 严格覆盖的；如果只做手工验证，通常更建议直接跑：

```bash
python3 -m pytest tests/unit/test_code_scan_providers.py -q
```

### 5.6 低层模型与存储验证

目标：验证模型约束和产物存储行为。

#### 5.6.1 模型约束

```bash
PYTHONPATH=src python3 - <<'PY'
from code_scan_agent.models import CodeSpan, ModelValidationError

try:
    CodeSpan(file_path="demo.py", start_line=10, end_line=9)
except ModelValidationError as exc:
    print(type(exc).__name__, str(exc))
PY
```

预期结果：抛出 `ModelValidationError`，说明非法代码区间被拦截。

#### 5.6.2 存储层

```bash
PYTHONPATH=src python3 - <<'PY'
from pathlib import Path
from tempfile import TemporaryDirectory
from code_scan_agent.storage import ArtifactStore

with TemporaryDirectory() as tmp_dir:
    store = ArtifactStore(runs_dir=Path(tmp_dir) / "artifacts" / "runs")
    scan_dir = store.create_run_dir("manual-store-demo")
    print(scan_dir.exists())
    print((scan_dir / "agent_runs").exists())
    print((scan_dir / "logs").exists())
PY
```

预期结果：输出应为 3 个 `True`。

如果你想验证 JSONL 重写是否生效，最直接的方式仍然是运行：

```bash
python3 -m pytest tests/unit/test_code_scan_storage.py -q
```

## 6. 推荐的排查顺序

当你改动代码后，不确定该先验证哪里时，可以按下面顺序来：

1. 改了配置解析、默认值或设置文件逻辑：先跑 `test_code_scan_config.py`
2. 改了接口发现、架构识别、发现脚本：先跑 `test_code_scan_discovery.py`
3. 改了任务生成、任务状态、facts 抽取：先跑 `test_code_scan_planning.py`
4. 改了 JSON 结构、模型字段、阶段名：先跑 `test_code_scan_models.py`
5. 改了落盘逻辑或运行目录布局：先跑 `test_code_scan_storage.py`
6. 改了 Provider 适配、结构化输出解析：先跑 `test_code_scan_providers.py`
7. 改了 CLI、`App.scan()`、`resume()`、`verify()`：先跑 `test_code_scan_cli.py`
8. 改动跨越多个阶段时：最后再跑 `tests/integration/test_scan_pipeline.py`

这样做可以先用更便宜的单元测试定位问题，再用集成测试确认整条链路没有被破坏。
