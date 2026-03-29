# Code Scan Label Studio E2E Spec

## 1. 文档目的

这份 spec 用来定义一个专项验证目标：针对本地真实项目 `/home/lb/source/label-studio`，确认 `code-scan-agent` 是否已经具备“完整运行链路”能力，并把当前基线、差距、任务和验收标准固定下来。

本文聚焦三件事：

- 把“真实项目能否跑完”与“扫描结果是否可信”拆开定义。
- 基于 `2026-03-29` 的真实运行结果，记录当前能力边界。
- 给出后续把 Label Studio 纳入稳定 E2E 验证样本所需的实现任务。

## 2. 文档元信息

| 字段 | 值 |
|---|---|
| 项目名 | `code-scan-agent` |
| 目标能力 | `Label Studio real-project E2E validation` |
| 当前状态 | `in_progress` |
| 最后更新 | `2026-03-29` |
| 当前负责人 | `Codex` |
| 主要依据 | `code-scan-agent/docs/specs/code-scan-v1-spec.md` |
| 补充依据 | `code-scan-agent/docs/code-scan-implementation-details.md` |

## 3. 目标项目画像

本次验证目标不是仓库内 fixture，而是本地真实项目：

- 项目路径：`/home/lb/source/label-studio`
- 项目版本：`1.24.0.dev0`
- Python 约束：`>=3.10,<4`
- 后端形态：`Django + Django REST Framework`
- 明确路由信号：
  - `label_studio/core/urls.py` 中存在大量 `path(...)` / `re_path(...)` / `include(...)`
  - `label_studio/users/urls.py` 中存在 `router.register(...)` 与用户相关 API
  - `label_studio/tasks/urls.py` 中存在 `api/tasks/`、`api/annotations/`、`api/drafts/` 等业务路由

这与当前 `code-scan-agent` v1 的主要覆盖面存在明显差异：当前实现主要支持 `FastAPI`、`Flask` 与 decorator 风格的 route fallback，对 Django `urlpatterns` / DRF router 并没有专项识别能力。

## 4. 当前基线结论

### 4.1 已完成的真实运行

在 `2026-03-29`，已针对真实项目执行如下命令：

```bash
cd /home/lb/source/learn-claude-code/code-scan-agent
/home/lb/miniconda3/bin/conda run -n code-scan-agent \
  python -m code_scan_agent.cli scan \
  --project-root /home/lb/source/label-studio \
  --categories authorization \
  --scan-id label-studio-real-baseline
```

随后又执行了：

```bash
cd /home/lb/source/learn-claude-code/code-scan-agent
/home/lb/miniconda3/bin/conda run -n code-scan-agent \
  python -m code_scan_agent.cli resume --scan-id label-studio-real-baseline
```

```bash
cd /home/lb/source/learn-claude-code/code-scan-agent
/home/lb/miniconda3/bin/conda run -n code-scan-agent \
  python -m code_scan_agent.cli verify --scan-id label-studio-real-baseline
```

运行目录：

- `code-scan-agent/artifacts/runs/label-studio-real-baseline/`

### 4.2 当前事实

本次真实运行表明：

- `scan -> resume -> verify` 三个 CLI 命令都可以对真实项目路径执行并完成。
- artifact 链可以完整产出，`run_state.json` 最终为 `completed`。
- 但 discovery 结果基本无效，当前只识别出 `1` 个接口，且该“接口”来自测试文件 `label_studio/tests/test_api.py`。
- `architecture_profile.json` 未识别出 `django` / `drf`，反而把测试文件当成 API entrypoint。
- `validation_report.json` 当前仍然给出 `precision=1.0`、`recall_hint=1.0`，说明现有抽样校验机制会被同一套错误规则“自证正确”。
- 最终 `summary.json` 为：
  - `interface_count=1`
  - `task_count=1`
  - `raw_finding_count=1`
  - `candidate_finding_count=0`
  - `verified_finding_count=0`

### 4.3 当前判定

因此，针对“是否能够针对真实项目完整运行链路”这个问题，当前结论需要拆成两层：

- 流程级结论：`可以`
  - 当前实现已经可以对 `/home/lb/source/label-studio` 走完整个 artifact-first CLI 闭环。
- 结果级结论：`还不可以认为有效`
  - 当前闭环主要证明了 orchestrator、artifact、resume/verify 机制可复用。
  - 但它还不能说明 `code-scan-agent` 已经具备对 Django/DRF 真实项目的有效接口发现与有效扫描能力。

### 4.4 最新实现进展

在同一天 `2026-03-29`，已基于本 spec 落地第一轮 Django/DRF 支持并重新执行：

```bash
cd /home/lb/source/learn-claude-code/code-scan-agent
PYTHONPATH=src python3 -m code_scan_agent.cli \
  --settings configs/settings.example.yaml \
  scan \
  --project-root /home/lb/source/label-studio \
  --categories authorization \
  --scan-id label-studio-offline-smoke-local2
```

随后完成：

```bash
cd /home/lb/source/learn-claude-code/code-scan-agent
PYTHONPATH=src python3 -m code_scan_agent.cli \
  --settings configs/settings.example.yaml \
  resume --scan-id label-studio-offline-smoke-local2
```

```bash
cd /home/lb/source/learn-claude-code/code-scan-agent
PYTHONPATH=src python3 -m code_scan_agent.cli \
  --settings configs/settings.example.yaml \
  verify --scan-id label-studio-offline-smoke-local2
```

当前结果：

- `architecture_profile.json.frameworks` 已识别出 `django` 与 `drf`
- `api_entrypoints` 已落到真实 `urls.py`，不再退化到测试文件
- `interfaces.json` 已生成 `161` 个真实接口，包含：
  - `/api/tasks/`
  - `/api/current-user/token`
  - `/api/version/`
- `tasks.json` 已生成 `161` 个任务，`target.file_path` 指向真实业务 handler 文件
- `validation_report.json` 当前为：
  - `matched=53`
  - `missing=0`
  - `precision=1.0`
  - `recall_hint=0.3333`
  - `needs_regeneration=false`
- `summary.json` 当前为：
  - `interface_count=161`
  - `task_count=161`
  - `candidate_finding_count=1`
  - `verified_finding_count=1`

这说明本轮实现已经把结论从“只证明能跑完”推进到了“对 Django/DRF 真实项目已经能发现一批真实业务接口并完成完整离线闭环”。  
同时也要保留一个审慎判断：`recall_hint` 仍明显偏低，说明当前 discovery 对 Label Studio 还不是全量覆盖，后续仍应继续优化 include 展开与复杂路由形态。

## 5. 本次 spec 的目标与非目标

### 5.1 本次必须达成

- 把 Label Studio 固化为一个“真实项目 E2E 验证样本”。
- 验证 `scan`、`resume`、`verify` 在真实项目路径上都能稳定完成。
- 把验收标准从“artifact 是否存在”升级为：
  - 流程闭环
  - discovery 有效性
  - 任务目标真实性
- 补齐 Django / DRF 的最小静态识别能力，使输出不再退化为测试文件伪接口。

### 5.2 本次明确不做

- 不要求一次性覆盖 Label Studio 全部 Python、前端和异步任务语义。
- 不要求本轮就完成高质量漏洞发现。
- 不要求支持 Django 所有动态路由玩法。
- 不把 Label Studio 的业务安全审计结果当作这份 spec 的交付物。

## 6. 验收标准

### 6.1 流程级验收

必须满足以下条件：

- `scan` 能对 `/home/lb/source/label-studio` 生成完整 artifact 链。
- `resume` 对已完成 run 不报错，且能正确识别“无剩余阶段需要恢复”。
- `verify` 能基于现有候选结果重写 `findings.final.jsonl`，即使候选数为 `0` 也应稳定完成。
- `run_state.json` 最终为：
  - `status=completed`
  - `current_phase=completed`
- `events.jsonl` 至少包含：
  - `discovering`
  - `planning`
  - `scanning`
  - `aggregating`
  - `verifying`
  - `completed`

### 6.2 Discovery 有效性验收

必须满足以下条件：

- `architecture_profile.json.frameworks` 至少包含 `django`，若识别到 DRF 线索可额外包含 `drf`。
- `api_entrypoints` 不能只落在测试目录；至少应包含以下文件中的一个或多个：
  - `label_studio/core/urls.py`
  - `label_studio/users/urls.py`
  - `label_studio/tasks/urls.py`
- `interfaces.json` 中不得把 `tests/`、`test_*.py`、`conftest.py`、`migrations/` 作为主接口来源。
- `interfaces.json` 中应至少出现一个真实业务路径样本，例如：
  - `/api/tasks/`
  - `/api/current-user/token`
  - `/api/version/`
- `validation_report.json` 不能在“全部接口都来自测试文件”的情况下仍返回通过。

### 6.3 任务与扫描有效性验收

必须满足以下条件：

- `tasks.json` 中的 `target.file_path` 主要指向真实业务 URL 或 API 处理代码，而不是测试函数。
- `raw_finding` 即使为空或全部为 `none`，其证据上下文也必须来自真实业务入口。
- 若发现结果全部被聚合丢弃，也必须能解释为“真实业务接口未触发规则”，而不是“根本没有扫到真实业务接口”。

## 7. 方案边界与实现方向

### 7.1 架构识别增强

需要在 `ArchitectureAnalyzer` 中补充以下静态信号：

- `django.conf`、`django.urls`、`rest_framework`、`DefaultRouter` 等 import 信号
- `urlpatterns = [...]`
- `path(...)` / `re_path(...)` / `include(...)`
- `router = routers.DefaultRouter()` / `router.register(...)`
- Django settings 中的 `INSTALLED_APPS`、`REST_FRAMEWORK`

预期结果：

- 真实 Django 项目不再因为缺少 decorator route 而被判定为“无框架”。
- `api_entrypoints` 优先指向 `urls.py` 一类路由聚合文件，而不是测试文件。

### 7.2 Discovery 规则增强

需要在 discovery 层补充以下能力：

- 识别 Django `urlpatterns`
- 展开 `path(...)` 与 `re_path(...)`
- 处理 `include('users.urls')`、`include((_api_urlpatterns, app_name), namespace='api')` 这类 include 形式
- 处理 DRF router 的 `register(prefix, viewset, basename=...)`
- 对 `.as_view()` 类视图生成基本 handler 线索
- 对 `tests/`、`test_*.py`、`conftest.py`、`migrations/` 默认排除

本轮允许是“best effort” 静态解析，不要求百分之百展开所有正则与动态拼接场景。

### 7.3 校验逻辑增强

需要修正当前 `DiscoveryValidator` 的自证问题，至少增加下面几条保护：

- 若识别到 `django` / `drf` 强信号，但 `interfaces.json` 只来自测试目录，则 `needs_regeneration=true`
- 若 `api_entrypoints` 全落在 `tests/`，直接判为异常
- 对 `urls.py` 文件进行优先抽样，而不是只围绕已识别接口做抽样
- 若发现 `urlpatterns` / `router.register(...)` 数量明显多于接口数，应下调 `recall_hint`

### 7.4 E2E 测试落地方式

Label Studio 仓库较大，不适合直接复制到 `tests/fixtures/`。因此建议：

- 保留现有 fixture 集成测试，继续作为离线最小闭环
- 新增一个“真实项目 smoke / e2e” 验证入口，直接接受绝对路径目标
- 该验证不进入默认 CI 强制路径，先作为本地或手动回归入口
- 若后续需要 CI 化，再考虑裁剪一个 Django/DRF 专项 fixture

## 8. 推荐验证矩阵

### 8.1 离线路径

目标：验证真实项目路径上的 orchestrator 闭环，不依赖外部模型。

```bash
cd /home/lb/source/learn-claude-code/code-scan-agent
/home/lb/miniconda3/bin/conda run -n code-scan-agent \
  python -m code_scan_agent.cli \
  --settings configs/settings.example.yaml \
  scan \
  --project-root /home/lb/source/label-studio \
  --categories authorization \
  --scan-id label-studio-offline-smoke
```

### 8.2 在线路径

目标：验证真实 provider 在真实项目上的完整链路。

```bash
cd /home/lb/source/learn-claude-code/code-scan-agent
/home/lb/miniconda3/bin/conda run -n code-scan-agent \
  python -m code_scan_agent.cli \
  scan \
  --project-root /home/lb/source/label-studio \
  --categories authorization \
  --scan-id label-studio-online-smoke
```

### 8.3 恢复与重验

```bash
cd /home/lb/source/learn-claude-code/code-scan-agent
/home/lb/miniconda3/bin/conda run -n code-scan-agent \
  python -m code_scan_agent.cli \
  resume --scan-id label-studio-online-smoke
```

```bash
cd /home/lb/source/learn-claude-code/code-scan-agent
/home/lb/miniconda3/bin/conda run -n code-scan-agent \
  python -m code_scan_agent.cli \
  verify --scan-id label-studio-online-smoke
```

## 9. 任务拆分

| ID | 任务 | 依赖 | 状态 | 说明 |
|---|---|---|---|---|
| T00 | 生成并提交本 spec | 无 | `done` | 固化真实项目 E2E 目标、基线和验收标准 |
| T01 | 用 `/home/lb/source/label-studio` 建立真实运行基线 | T00 | `done` | 已完成 `scan/resume/verify` 基线验证，当前结论为“流程通、结果弱” |
| T02 | 在架构分析层补充 Django / DRF 信号识别 | T01 | `done` | 已识别 `django` / `drf` 与真实 `urls.py` entrypoints |
| T03 | 在 discovery 层补充 `urlpatterns` / `include` / DRF router 解析 | T02 | `done` | 已支持本地 list include、`.as_view()` 与 `router.register(...)` 基本展开 |
| T04 | 加入测试/迁移文件过滤策略 | T03 | `done` | 已默认排除 `tests/`、`test_*.py`、`conftest.py`、`migrations/` |
| T05 | 强化 discovery validator，避免自证通过 | T03 | `done` | 已加入 Django/DRF 强信号保护、`urls.py` 优先抽样与低召回告警 |
| T06 | 新增真实项目 smoke 验证脚本或集成测试入口 | T04,T05 | `done` | 已新增本地 smoke 脚本 `scripts/run_real_project_smoke.py` 和 Django/DRF 集成回归 |
| T07 | 重新在 Label Studio 上跑 `scan/resume/verify` 并记录结果 | T06 | `done` | 已完成 `label-studio-offline-smoke-local2`，结果为“离线闭环已通过，coverage 仍待提升” |

## 10. 风险与注意事项

- Label Studio 路由分散在多个 `urls.py` 中，且包含多级 `include(...)`，静态展开难度高于 FastAPI fixture。
- DRF `router.register(...)` 生成的 REST 路径并不直接体现在 decorator 上，现有 parser 需要专门适配。
- 仅凭抽样校验很容易被错误规则“自证正确”，必须把框架信号和文件类型一起纳入判定。
- 若真实 provider 参与扫描，运行时间会明显高于 `mock`；因此 spec 必须同时保留离线和在线两套验证路径。

## 11. 最终判定口径

本 spec 完成后，对“`code-scan-agent` 是否能够针对真实项目完整运行链路”应统一使用下面的判定口径：

- 若只要求 CLI、artifact、resume/verify 全部闭环：当前已经满足。
- 若要求在 Label Studio 这种 Django/DRF 真实项目上发现真实业务接口并基于其生成有效任务：当前已具备首轮可用能力，离线闭环已通过，但 discovery coverage 仍待继续提升。
