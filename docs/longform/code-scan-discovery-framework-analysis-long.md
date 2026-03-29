# code-scan-agent Discovery 机制分析：如何支持不同框架接口获取

> 这是 `docs/longform/` 下的长文参考文件，仅供人类补查细节，不供 agent 直接整篇读取。agent 必须先从入口页开始，只能按需局部查阅本文件。

## 1. 文档目标

本文分析 `code-scan-agent` 中 Discovery 阶段的设计与实现，重点回答四个问题：

- Discovery 是如何工作的
- 它如何支持获取不同框架的 HTTP 接口
- 当前方案的优点和不足是什么
- 后续可以如何改进

这里讨论的“支持不同框架接口获取”，实际上分成两层：

1. `ArchitectureAnalyzer + DiscoveryScriptResolver` 负责识别项目画像，并选择合适的 discovery 脚本
2. `scripts/discover_interfaces.py + source_inspector.py` 负责真正从源码里抽取接口

这两层组合起来，才构成完整的 Discovery 能力链路。

## 2. Discovery 在整体流程中的位置

项目设计文档已经把 Discovery 放在扫描前半段的固定闭环中：

1. `architecture/analyzer.py` 先生成 `architecture_profile.json`
2. `discovery/reuse.py` 根据画像寻找可复用脚本
3. `discovery/runner.py` 执行脚本生成 `interfaces.json`
4. `discovery/validator.py` 对结果做抽样校验，必要时触发重新生成

这条链路的好处是职责清晰：

- 架构识别负责“判断项目像什么”
- 脚本选择负责“选谁来做”
- 脚本执行负责“实际产出接口”
- 结果校验负责“兜底防止明显错误”

## 3. 当前如何支持不同框架

### 3.1 第一层：用架构画像决定“应该用什么 discovery 脚本”

`ArchitectureAnalyzer` 会遍历 Python 文件，基于 import、路由声明和 OpenAPI 产物建立 `ArchitectureProfile`。当前它能识别的主要静态信号包括：

- `fastapi` import
- `flask` import
- `django` / `rest_framework` import
- `urlpatterns`
- `path(...)` / `re_path(...)` / `include(...)`
- `DefaultRouter` / `SimpleRouter` / `router.register(...)`
- `INSTALLED_APPS` / `REST_FRAMEWORK`

除了这些显式信号，它还会直接调用 `discover_interfaces_in_file()` 做一次轻量探测：

- 如果某个文件能直接抽出接口，且不是 Django/DRF 风格，就把它归入 `decorator` 路由风格
- 如果抽出的接口属于 Django/DRF，则把 `urls.py` 归为主要入口

这样得到的 `ArchitectureProfile` 至少会包含：

- `languages`
- `frameworks`
- `route_styles`
- `api_entrypoints`
- `openapi_sources`
- `service_roots`
- `evidence`

随后 `DiscoveryScriptResolver` 会读取脚本旁边的 `.meta.json` 能力声明，并拿脚本能力与 `ArchitectureProfile` 做匹配。当前内置脚本 `scripts/discover_interfaces.meta.json` 声明支持：

- 语言：`python`
- 框架：`fastapi`、`flask`、`django`、`drf`
- 路由风格：`decorator`、`urlpatterns`、`router`

也就是说，当前系统对“不同框架”的第一层支持，本质上是：

- 先从仓库中识别出项目框架特征
- 再根据脚本能力声明选择匹配度最高的脚本

这一步并不直接抽接口，但它决定了后续会不会把对的脚本用在对的项目上。

### 3.2 第二层：用 `source_inspector` 直接抽取接口

真正的接口提取发生在 `source_inspector.py` 中。当前实现本质上是一个面向 Python AST 的静态路由解析器。

它的入口很简单：

- `discover_interfaces(project_root)` 遍历项目里的 Python 文件
- `discover_interfaces_in_file(file_path, project_root)` 逐文件抽取接口

它默认会忽略这些目录或文件：

- `tests`
- `migrations`
- `node_modules`
- `site-packages`
- `venv/.venv`
- `conftest.py`
- `test_*.py`

这一步很关键，因为 discovery 的目标是“业务接口”，不是测试样例或依赖目录里的伪接口。

## 4. 按框架拆解接口获取方式

### 4.1 FastAPI / Flask：基于装饰器路由获取

对 FastAPI 和 Flask，核心机制是“函数装饰器 + router/app 上下文”。

#### 识别方式

`_collect_router_contexts()` 会识别如下构造：

- `FastAPI(...)`
- `APIRouter(...)`
- `Flask(...)`
- `Blueprint(...)`

并把它们记录成路由上下文，重点保存：

- 框架类型
- 前缀信息

然后 `_collect_include_prefixes()` 继续向上补齐挂载关系：

- FastAPI：`include_router(...)`
- Flask：`register_blueprint(...)`

最后 `_extract_interfaces_from_function()` 会扫描函数装饰器，交给 `_parse_route_decorator()` 解析。

#### 已支持的典型语法

- `@app.get("/health")`
- `@router.post("/users/{id}")`
- `@app.api_route("/x", methods=["GET", "POST"])`
- `@app.route("/x", methods=["GET"])`

这意味着：

- FastAPI 的 `app/router + decorator + prefix` 模式已支持
- Flask 的 `app/blueprint + route + url_prefix` 模式在代码分支上已支持

#### 产出内容

对每个接口，最终都会落成 `InterfaceRecord`，至少包含：

- `method`
- `path`
- `file_path`
- `line`
- `module`
- `framework`
- `handler`
- `auth_hint`

#### 这里的特点

这个实现不是通过框架运行时去取路由表，而是通过 AST 还原声明式路由，因此：

- 不需要启动应用
- 不依赖环境变量、数据库或框架初始化
- 对纯源码扫描很友好

### 4.2 Django：基于 `urlpatterns` 展开路由树

对 Django，核心机制是“从 `urlpatterns` 递归展开路由结构”。

#### 识别方式

`_extract_django_interfaces()` 先检查文件里是否存在：

- `urlpatterns`
- 或者其他 `*urlpatterns` 变量别名

然后通过 `_collect_route_collections()`、`_walk_route_assignments()`、`_record_route_assignment()` 把这些路由集合记录下来，再由 `_expand_route_collection()` 递归展开。

#### 已支持的典型语法

- `urlpatterns = [...]`
- `urlpatterns += [...]`
- `path(...)`
- `re_path(...)`
- `include("users.urls")`
- `include((_api_urlpatterns, app_name), namespace="api")`
- `router.urls`

也就是说，它不只是识别单层 `urls.py`，还能处理多层 include 和中间变量转发。

#### handler 解析方式

路由展开后，目标 handler 会交给 `_build_handler_interfaces()` 处理：

- 函数视图：走 `_HandlerResolver.resolve_function()`
- 类视图：识别 `.as_view()` 并走 `_HandlerResolver.resolve_class()`

这里 `_HandlerResolver` 会根据 import 和模块路径，把 handler 反查到真正定义它的 Python 文件和行号，而不是停留在 `urls.py` 这一层。

### 4.3 DRF：基于 `APIView` / `ViewSet` / `Router` 展开 REST 接口

DRF 是当前 Discovery 里最“专门化”的一块，说明作者已经意识到 Django 路由声明本身不足以完整表达 REST 接口。

#### 支持 1：`APIView.as_view()`

如果路由目标是 `SomeAPIView.as_view()`，系统会：

- 解析类定义
- 读取类里的 `get/post/patch/delete/...` 方法
- 生成对应 HTTP method 的接口记录

如果类里没有明确方法，还会尝试回退到首个可见方法，避免完全丢失接口。

#### 支持 2：`DefaultRouter` / `SimpleRouter`

`_collect_router_registrations()` 会收集：

- `router = routers.DefaultRouter()`
- `router.register("users", api.UserAPI, basename="user")`

之后 `_expand_router_urls()` 会把一个 ViewSet 展开成典型 REST 路由：

- 集合路由
  - `GET` -> `list`
  - `POST` -> `create`
- 详情路由
  - `GET` -> `retrieve`
  - `PUT` -> `update`
  - `PATCH` -> `partial_update`
  - `DELETE` -> `destroy`

并自动补出类似：

- `/api/users/`
- `/api/users/{id}/`

这样的路径。

#### 支持 3：`@action`

`_collect_action_routes()` 还能识别 DRF ViewSet 里的：

- `@action(detail=True, methods=["post"], url_path="rotate-token")`

并根据 `detail=True/False` 决定它挂在详情路由还是集合路由下。

#### 支持 4：`http_method_names`

`_class_http_methods()` 会读取：

- `http_method_names = ["get", "post", ...]`

这样在展开 ViewSet 时，能够裁掉不应出现的 HTTP 方法，减少误报。

## 5. 当前支持矩阵

基于代码实现，当前可以总结出一张简化矩阵：

| 框架 | 当前支持方式 | 支持程度 | 备注 |
| --- | --- | --- | --- |
| FastAPI | decorator + router prefix + `include_router` | 较完整 | 有 fixture 和单测覆盖 |
| Flask | decorator + blueprint prefix + `register_blueprint` | 中等 | 代码分支存在，但当前仓库缺少专门 fixture/单测 |
| Django | `urlpatterns` + `path/re_path/include` + handler 反查 | 较完整 | 已覆盖多层 include 和别名列表 |
| DRF | `APIView.as_view()` + `Router.register()` + `ViewSet` + `@action` | 较完整 | 是当前最有框架定制意识的一部分 |

## 6. 当前方案的优点

### 6.1 优点一：分层清晰，方便扩展

当前 Discovery 不是把“框架识别、脚本选择、接口抽取、结果校验”揉成一个大函数，而是拆成了四层。

这带来两个直接收益：

- 新增框架时，可以先补 `ArchitectureAnalyzer` 的识别信号
- 再补 `source_inspector` 的具体解析规则，而不必重写整个 Discovery

### 6.2 优点二：静态解析友好，不依赖运行环境

它完全基于源码和 AST 工作，不需要：

- 启动 Web 服务
- 配置数据库
- 导入项目运行时依赖

对安全扫描来说，这很有价值，因为很多目标仓库本来就不能直接跑起来。

### 6.3 优点三：对 Django/DRF 做了超出“装饰器扫描”的专门适配

很多简单扫描器只能处理 FastAPI/Flask 这类 decorator route；当前实现已经进一步支持：

- `urlpatterns`
- `include(...)`
- `router.register(...)`
- `APIView.as_view()`
- `ViewSet`
- `@action`

这让它至少具备了扫描传统 Python Web 项目的基础能力，而不只是现代 decorator 风格项目。

### 6.4 优点四：结果里保留了足够多的上下文

`InterfaceRecord` 不只是保存 path 和 method，还带有：

- handler
- module
- framework
- auth_hint
- file_path + line

这对后续 task planning 和 checker 阶段很重要，因为下游不需要再从零做 handler 回溯。

### 6.5 优点五：有基本的误报抑制和校验闭环

当前实现做了两层控制：

1. 扫描时直接忽略 `tests/`、`migrations/`、`conftest.py` 等噪声源
2. `DiscoveryValidator` 会抽样验证结果，发现缺失、错位或测试目录伪接口时要求重新生成

这让 Discovery 至少不是“跑出 JSON 就算成功”。

## 7. 当前方案的不足

### 7.1 不足一：脚本能力声明是静态的，真实能力和声明可能脱节

`discover_interfaces.meta.json` 声明脚本支持 `fastapi/flask/django/drf`，但从当前测试覆盖来看：

- FastAPI 有 fixture 和单测
- Django/DRF 有 fixture 和单测
- Flask 只有代码分支，没有对应 fixture 和单测

这意味着“声明支持 Flask”目前更像是实现意图，而不是充分验证后的能力结论。

### 7.2 不足二：当前框架扩展点仍偏“硬编码”

`source_inspector.py` 的框架支持主要靠一系列 if/else 和规则函数：

- 识别 `FastAPI/APIRouter`
- 识别 `Flask/Blueprint`
- 识别 `urlpatterns`
- 识别 `DefaultRouter/SimpleRouter`
- 识别 `APIView/ViewSet`

这在当前规模下没问题，但继续扩展到更多框架时，文件会越来越大，规则之间也更容易互相影响。

### 7.3 不足三：对动态路由和运行时注册能力有限

当前实现非常适合“静态声明式路由”，但对下面这类场景会比较吃力：

- 路由前缀由变量拼接生成
- 路由集合由函数返回
- 通过循环批量注册路由
- 动态导入模块后再挂载
- Flask/FastAPI 中通过中间封装函数注册路由

文档里也明确把当前目标定义为 best effort，而不是百分之百展开所有动态场景。

### 7.4 不足四：`ArchitectureAnalyzer` 和 `DiscoveryValidator` 之间存在一定“同源偏差”

`ArchitectureAnalyzer` 会调用 `discover_interfaces_in_file()` 作为辅助信号；`DiscoveryValidator` 也会再次调用同一个静态解析器做抽样验证。

这意味着：

- 如果 `source_inspector` 自身有系统性盲点
- analyzer 和 validator 可能同时继承这个盲点

虽然当前 validator 已经针对 Django/DRF 增加了 `urls.py` 优先抽样、测试目录保护、路由信号计数等补救，但它仍然不是完全独立的“第二裁判”。

### 7.5 不足五：验证覆盖仍偏向 FastAPI 与 Django/DRF

当前单测已经验证：

- FastAPI 架构识别
- Django/DRF 架构识别
- FastAPI 接口提取
- Django/DRF 接口提取
- validator 的完整/缺失/测试目录异常判断

但还缺少这些专项覆盖：

- Flask fixture
- Django class-based view 的更多变体
- DRF nested router 或第三方 router
- 正则路由中更复杂的 path 归一化
- 大型项目中的多 app、多层 include、局部循环依赖

## 8. 改进建议

### 8.1 建议一：把“框架解析器”从大文件规则拆成插件式能力

当前最值得做的工程化改进，是把 `source_inspector.py` 中的不同框架逻辑拆成独立解析器，例如：

- `fastapi_parser.py`
- `flask_parser.py`
- `django_parser.py`
- `drf_parser.py`

统一暴露类似接口：

```python
class FrameworkDiscoveryPlugin(Protocol):
    def detect(self, tree: ast.AST, imports: dict[str, str]) -> bool: ...
    def extract(self, file_path: Path, project_root: Path, context: DiscoveryContext) -> list[InterfaceRecord]: ...
```

好处是：

- 新框架接入成本更低
- 单测边界更清晰
- 不同框架规则不会继续堆在一个超大文件里

### 8.2 建议二：让 capability metadata 更细粒度、更可验证

现在脚本能力声明只有：

- 语言
- 框架
- 路由风格

建议补充更细粒度的字段，例如：

- `supported_constructs`
  - `include_router`
  - `register_blueprint`
  - `urlpatterns`
  - `router.register`
  - `as_view`
  - `viewset_action`
- `validation_status`
  - `implemented`
  - `tested`
  - `experimental`

这样脚本选择时就不只是“这个脚本说自己支持 Flask”，而是能表达“它支持 Flask Blueprint，但仍处于 experimental”。

### 8.3 建议三：补齐 Flask fixture 和专项单测

这是当前最直接、性价比最高的改进。

建议至少新增一个 Flask fixture，覆盖：

- `app.route`
- `Blueprint.route`
- `register_blueprint`
- `url_prefix`
- `methods=["GET", "POST"]`
- 带鉴权 decorator 的 handler

这样可以把“代码里有 Flask 分支”提升为“仓库里已验证 Flask 支持”。

### 8.4 建议四：增加“静态 AST + 轻量运行时探针”的双轨模式

当前完全静态解析是合理默认值，但可以考虑给 Discovery 增加可选模式：

- 默认：纯静态 AST
- 可选：在安全受控环境中做轻量运行时探针

例如：

- FastAPI：尝试读取 `app.routes`
- Flask：尝试读取 `app.url_map`
- Django：尝试读取 resolver tree

这不应该替代静态模式，但可以在以下场景作为增强：

- 静态解析结果过少
- validator 判定 `needs_regeneration=true`
- 项目框架信号很强但接口数明显偏低

### 8.5 建议五：让 validator 引入“异源证据”

为了降低自证问题，可以让 validator 不只依赖 `discover_interfaces_in_file()`，而是增加一些异源比对：

- 路由声明计数与接口数比对
- OpenAPI 产物和接口结果比对
- 对 `urls.py`、`main.py`、`router.py` 一类入口文件做结构性断言
- 对高置信框架使用专门的 sanity check

例如：

- FastAPI 项目里，如果存在 `FastAPI()` 和多个 `@router.get/@app.post`，但 discovery 只有 1 个接口，应直接降置信
- Django/DRF 项目里，如果 `router.register(...)` 有 6 处，但结果只有 1 个 path，也应直接触发重生成

### 8.6 建议六：把“路径规范化”抽成统一层

当前不同框架下都在做 path/prefix 拼接和规范化，但规则散落在多个 helper 里。

建议单独抽出统一的 path normalizer，专门处理：

- 前后斜杠
- Django `<int:pk>` 到统一占位格式
- DRF detail path 的 `{id}/`
- 正则路由到近似 REST path 的映射

这样后续做多框架比对、接口去重、下游 task 生成时会更稳定。

## 9. 结论

当前 `code-scan-agent` 的 Discovery 已经不是一个“只扫 decorator”的简化版实现，而是形成了比较完整的两层能力：

1. 用 `ArchitectureAnalyzer + ScriptResolver` 判断项目框架和可复用脚本
2. 用 `source_inspector` 针对 FastAPI、Flask、Django、DRF 进行静态接口抽取

从实际成熟度看：

- FastAPI：能力完整，且已有测试证明
- Django/DRF：是当前实现最强的一块，已经具备真实项目可用的基础形态
- Flask：代码层面已接入，但验证层面仍偏弱

它的最大优点是离线、静态、分层清晰，适合安全扫描前置的“接口基线提取”；最大短板则是规则仍偏硬编码、对动态场景能力有限、Flask 等分支缺少足够测试闭环。

如果下一步只做一件最有价值的事，我会优先建议：

- 先补齐 Flask fixture 与单测

如果下一步要做一件最有长期价值的事，我会优先建议：

- 把 `source_inspector` 重构成插件式框架解析器体系

这样可以在不破坏当前闭环的前提下，把 Discovery 从“当前可用”推进到“可持续扩展”。
