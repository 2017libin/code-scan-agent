# Discovery 专题：框架支持与接口提取方式

返回：[文档导航](../README.md) | [Discovery 入口](../code-scan-discovery-framework-analysis.md) | [当前流水线](./current-pipeline.md)

## 这篇文档回答什么

这篇文档聚焦“不同 Python Web 框架的接口是怎么被抽出来的”。

## FastAPI / Flask

这两类框架主要依赖“装饰器 + 路由上下文”：

- 识别 `FastAPI`、`APIRouter`、`Flask`、`Blueprint` 等上下文对象。
- 解析 `include_router(...)`、`register_blueprint(...)` 等挂载关系。
- 从 `@app.get(...)`、`@router.post(...)`、`@app.route(...)` 等装饰器中抽取路径、方法和 handler。

这条链路的优点是静态解析友好，不依赖应用真实启动。

## Django

Django 的核心在 `urlpatterns`：

- 识别 `path(...)`、`re_path(...)`、`include(...)` 等路由声明。
- 递归展开 `urls.py` 树。
- 继续解析 handler 指向的 view 或 controller 入口。

Django 的关键不是装饰器，而是把路由树展开完整。

## Django REST Framework

DRF 需要额外处理三类能力：

- `APIView.as_view()` 形式的类视图。
- `DefaultRouter` / `SimpleRouter` 的注册与自动路由。
- `@action`、`http_method_names` 这类 DRF 扩展语义。

所以 DRF 不能只靠普通 Django 路由解析，还要理解 REST 风格扩展。

## 当前支持矩阵

目前的支持重心是：

- 已有较完整静态支持：FastAPI、Flask、Django、DRF
- 依赖 AST 与规则解析，不依赖真实运行环境
- 对动态路由、运行时注册和非常规封装仍然有限

## 什么时候看下一篇

- 你想知道这些支持为什么仍可能漏报：看 [`improvement-roadmap.md`](./improvement-roadmap.md)
- 你想给 Discovery 加 LLM 辅助：看 [`llm-enhancement-plan.md`](./llm-enhancement-plan.md)
- 你想看对应实现文件：看 [`../implementation/runtime-flow-and-module-map.md`](../implementation/runtime-flow-and-module-map.md)
