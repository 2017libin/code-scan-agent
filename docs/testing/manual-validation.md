# 手工验证与回归顺序

返回：[测试导航](./README.md) | [测试指南入口](../code-scan-tests-guide.md) | [测试清单](./test-inventory.md)

这篇保留“手工怎么验证”的步骤。命令基础解释请看 [`python-test-quickstart.md`](./python-test-quickstart.md)。

## 1. 配置加载验证

目标：验证配置文件优先级、YAML 读取、默认值补齐。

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

- 如果同时存在 `configs/settings.yaml` 和 `configs/settings.example.yaml`，输出路径应优先指向前者
- 如果 YAML 中只覆盖了部分字段，其余字段仍应保留默认值

## 2. 发现阶段验证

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
  - 预期包含 `python`、`fastapi`、`decorator`、`app/main.py`
- `artifacts/runs/manual-fastapi-auth/script_match.json`
  - 预期 `source` 为 `scripts`，脚本路径指向 `scripts/discover_interfaces.py`
- `artifacts/runs/manual-fastapi-auth/interfaces.json`
  - 预期有 3 个接口
  - `GET /health` 不带鉴权线索
  - `GET /api/users/{user_id}` 和 `POST /api/users/{user_id}/roles` 的 `auth_hint` 应包含 `Depends`
- `artifacts/runs/manual-fastapi-auth/validation_report.json`
  - 预期 `needs_regeneration` 为 `false`

如果你只想单独跑发现脚本，也可以直接执行：

```bash
python3 scripts/discover_interfaces.py \
  --project-root tests/fixtures/apps/fastapi_auth_demo \
  --interfaces /tmp/manual-interfaces.json
```

预期 `/tmp/manual-interfaces.json` 中仍然是 3 个接口。

## 3. 任务规划与状态流转验证

目标：验证 `interfaces.json -> tasks.json -> task_facts.jsonl -> events.jsonl` 的衔接是否正确。

复用上一步生成的 `manual-fastapi-auth` 运行目录，重点检查：

- `artifacts/runs/manual-fastapi-auth/tasks.json`
  - 预期有 3 个任务
  - `task_id` 依次是 `task-0001`、`task-0002`、`task-0003`
  - 每个任务的 `requested_categories` 都包含 `authorization`
- `artifacts/runs/manual-fastapi-auth/task_facts.jsonl`
  - 预期有 3 行
  - 对应 `/api/users/{user_id}` 的任务里，`facts.auth.auth_middleware` 应包含 `require_user`
- `artifacts/runs/manual-fastapi-auth/events.jsonl`
  - 预期能看到 `task_started`、`task_facts_ready`、`task_completed` 等事件

如果你要专门验证某个受保护接口的事实提取，可以直接检索：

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

## 4. CLI 闭环验证

目标：验证 `scan`、`resume`、`verify` 三个 CLI 子命令是否能按设计工作。

### 4.1 验证 `scan`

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

### 4.2 验证 `resume`

最有价值的方式，是模拟“已经做完规划和事实提取，但尾部阶段还没完成”的中断现场：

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

- 命令返回 `status: "completed"`
- `findings.final.jsonl` 再次出现 2 条结果
- `summary.json` 的 `status` 回到 `completed`

### 4.3 验证 `verify`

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

- `findings.final.jsonl` 被重新写回，并且有 2 条结果
- `events.jsonl` 中能看到 `verifying` 和 `completed` 阶段事件

## 5. Provider 选择与启动期失败验证

目标：验证 Provider 的选择逻辑、OpenAI 配置要求和启动期失败行为。

### 5.1 验证没有 API Key 时直接失败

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

### 5.2 验证真实 Provider 配置链路

如果你已经安装了对应 extra，并且环境变量里存在真实 API Key，可以继续验证：

- `python3 -m pip install -e '.[openai]'`

然后再次构造 `LlmSettings(provider="openai", ...)`，预期返回的 provider 类型是 `OpenAIDecisionProvider`。

如果只是做手工回归，通常更建议直接跑：

```bash
python3 -m pytest tests/unit/test_code_scan_providers.py -q
```

## 6. 低层模型与存储验证

目标：验证模型约束和产物存储行为。

### 6.1 模型约束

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

### 6.2 存储层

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

## 7. 推荐的排查顺序

当你改动代码后，不确定该先验证哪里时，可以按下面顺序来：

1. 改了配置解析、默认值或设置文件逻辑：先跑 `test_code_scan_config.py`
2. 改了接口发现、架构识别、发现脚本：先跑 `test_code_scan_discovery.py`
3. 改了任务生成、任务状态、facts 抽取：先跑 `test_code_scan_planning.py`
4. 改了 JSON 结构、模型字段、阶段名：先跑 `test_code_scan_models.py`
5. 改了落盘逻辑或运行目录布局：先跑 `test_code_scan_storage.py`
6. 改了 Provider 适配、结构化输出解析：先跑 `test_code_scan_providers.py`
7. 改了 CLI、`App.scan()`、`resume()`、`verify()`：先跑 `test_code_scan_cli.py`
8. 改动跨越多个阶段时：最后再跑 `tests/integration/test_scan_pipeline.py`
