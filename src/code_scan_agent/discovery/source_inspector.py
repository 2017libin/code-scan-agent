"""Static source inspection helpers used by the discovery pipeline."""

from __future__ import annotations

import ast
import hashlib
import re
from dataclasses import dataclass, field
from pathlib import Path

from code_scan_agent.models import InterfaceRecord

HTTP_METHODS = {
    "delete",
    "get",
    "head",
    "options",
    "patch",
    "post",
    "put",
}
IGNORED_PATH_PARTS = {
    "__pycache__",
    ".git",
    ".hg",
    ".mypy_cache",
    ".pytest_cache",
    ".ruff_cache",
    ".tox",
    ".venv",
    "build",
    "dist",
    "node_modules",
    "site-packages",
    "venv",
    "tests",
    "migrations",
}
IGNORED_FILE_NAMES = {
    "conftest.py",
}
VIEWSET_COLLECTION_ROUTES = (
    ("GET", "list"),
    ("POST", "create"),
)
VIEWSET_DETAIL_ROUTES = (
    ("GET", "retrieve"),
    ("PUT", "update"),
    ("PATCH", "partial_update"),
    ("DELETE", "destroy"),
)


@dataclass(slots=True)
class _RouterContext:
    framework: str
    prefix: str = ""


@dataclass(slots=True)
class _RouterRegistration:
    prefix: str
    view_expr: ast.expr
    line: int
    basename: str | None = None


@dataclass(slots=True)
class _ActionRoute:
    methods: list[str]
    detail: bool
    path: str
    line: int
    handler_name: str
    auth_hint: str | None


@dataclass(slots=True)
class _ResolvedClass:
    file_path: str
    module_name: str
    class_name: str
    framework: str | None
    method_nodes: dict[str, ast.FunctionDef | ast.AsyncFunctionDef]
    allowed_http_methods: list[str]
    actions: list[_ActionRoute] = field(default_factory=list)

    def fallback_node(self) -> ast.FunctionDef | ast.AsyncFunctionDef | None:
        candidates = [
            node
            for name, node in self.method_nodes.items()
            if not name.startswith("_")
        ]
        if not candidates:
            return None
        return min(candidates, key=lambda item: item.lineno)


@dataclass(slots=True)
class _ModuleDefinitions:
    relative_path: str
    module_name: str
    tree: ast.AST
    functions: dict[str, ast.FunctionDef | ast.AsyncFunctionDef]
    classes: dict[str, ast.ClassDef]


class _HandlerResolver:
    def __init__(self, project_root: Path) -> None:
        self.project_root = project_root
        self._module_cache: dict[str, _ModuleDefinitions | None] = {}
        self._search_roots = [project_root] + [
            candidate
            for candidate in sorted(project_root.iterdir())
            if candidate.is_dir() and (candidate / "__init__.py").exists()
        ]

    def resolve_function(
        self,
        target_expr: ast.expr,
        imports: dict[str, str],
        current_module: str,
        fallback_framework: str | None,
    ) -> tuple[str, str, int, str | None, str | None, list[str]] | None:
        symbol_path = _resolve_symbol_path(target_expr, imports, current_module)
        if not symbol_path:
            return None

        resolved = self._resolve_symbol(symbol_path)
        if resolved is None:
            return None
        module_defs, symbol_parts = resolved
        if not symbol_parts:
            return None

        function_node = module_defs.functions.get(symbol_parts[-1])
        if function_node is None:
            return None

        methods = _function_http_methods(function_node) or ["GET"]
        auth_hint = _detect_auth_hint(function_node)
        handler_name = function_node.name
        return (
            module_defs.relative_path,
            module_defs.module_name,
            function_node.lineno,
            handler_name,
            auth_hint,
            methods,
        )

    def resolve_class(
        self,
        target_expr: ast.expr,
        imports: dict[str, str],
        current_module: str,
        fallback_framework: str | None,
    ) -> _ResolvedClass | None:
        symbol_path = _resolve_symbol_path(target_expr, imports, current_module)
        if not symbol_path:
            return None

        resolved = self._resolve_symbol(symbol_path)
        if resolved is None:
            return None
        module_defs, symbol_parts = resolved
        if not symbol_parts:
            return None

        class_name = symbol_parts[-1]
        class_node = module_defs.classes.get(class_name)
        if class_node is None:
            return None

        method_nodes = {
            node.name: node
            for node in class_node.body
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
        }
        allowed_http_methods = _class_http_methods(class_node)
        actions = _collect_action_routes(class_node)
        framework = _class_framework(class_node, fallback_framework)
        return _ResolvedClass(
            file_path=module_defs.relative_path,
            module_name=module_defs.module_name,
            class_name=class_name,
            framework=framework,
            method_nodes=method_nodes,
            allowed_http_methods=allowed_http_methods,
            actions=actions,
        )

    def _resolve_symbol(self, symbol_path: str) -> tuple[_ModuleDefinitions, list[str]] | None:
        parts = [part for part in symbol_path.split(".") if part]
        for index in range(len(parts), 0, -1):
            module_name = ".".join(parts[:index])
            module_defs = self._load_module(module_name)
            if module_defs is not None:
                return module_defs, parts[index:]
        return None

    def _load_module(self, module_name: str) -> _ModuleDefinitions | None:
        if module_name in self._module_cache:
            return self._module_cache[module_name]

        module_parts = module_name.split(".")
        relative_candidates = [
            Path(*module_parts).with_suffix(".py"),
            Path(*module_parts) / "__init__.py",
        ]

        result: _ModuleDefinitions | None = None
        for search_root in self._search_roots:
            for relative_path in relative_candidates:
                absolute_path = search_root / relative_path
                if not absolute_path.exists() or not absolute_path.is_file():
                    continue
                try:
                    source = absolute_path.read_text(encoding="utf-8")
                    tree = ast.parse(source, filename=str(absolute_path))
                except (OSError, SyntaxError, UnicodeDecodeError):
                    continue

                functions = {
                    node.name: node
                    for node in tree.body
                    if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
                }
                classes = {
                    node.name: node
                    for node in tree.body
                    if isinstance(node, ast.ClassDef)
                }
                relative_from_project = str(absolute_path.relative_to(self.project_root))
                result = _ModuleDefinitions(
                    relative_path=relative_from_project,
                    module_name=_module_name(relative_from_project),
                    tree=tree,
                    functions=functions,
                    classes=classes,
                )
                break
            if result is not None:
                break

        self._module_cache[module_name] = result
        return result


def iter_python_files(project_root: str | Path) -> list[Path]:
    """Return all relevant Python files under the target project root."""

    root = Path(project_root).expanduser().resolve()
    candidates: list[Path] = []
    for path in root.rglob("*.py"):
        if not path.is_file():
            continue
        if _is_ignored_python_path(path, root):
            continue
        candidates.append(path)
    return sorted(candidates)


def discover_interfaces(project_root: str | Path) -> list[InterfaceRecord]:
    """Extract a best-effort list of HTTP interfaces from Python source files."""

    root = Path(project_root).expanduser().resolve()
    interfaces: list[InterfaceRecord] = []
    for file_path in iter_python_files(root):
        interfaces.extend(discover_interfaces_in_file(file_path, root))
    return _deduplicate_interfaces(interfaces)


def discover_interfaces_in_file(file_path: str | Path, project_root: str | Path) -> list[InterfaceRecord]:
    """Extract HTTP interfaces from a single Python source file."""

    resolved_file = Path(file_path).expanduser().resolve()
    resolved_root = Path(project_root).expanduser().resolve()
    if _is_ignored_python_path(resolved_file, resolved_root):
        return []

    try:
        text = resolved_file.read_text(encoding="utf-8")
        tree = ast.parse(text, filename=str(resolved_file))
    except (OSError, SyntaxError, UnicodeDecodeError):
        return []

    relative_file = str(resolved_file.relative_to(resolved_root))
    module_name = _module_name(relative_file)
    imports = _collect_import_map(tree, module_name)
    routers = _collect_router_contexts(tree)
    include_prefixes = _collect_include_prefixes(tree)
    resolver = _HandlerResolver(resolved_root)

    interfaces: list[InterfaceRecord] = []
    for node in tree.body:
        if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        interfaces.extend(
            _extract_interfaces_from_function(
                node=node,
                relative_file=relative_file,
                module_name=module_name,
                routers=routers,
                include_prefixes=include_prefixes,
            )
        )

    interfaces.extend(
        _extract_django_interfaces(
            tree=tree,
            relative_file=relative_file,
            module_name=module_name,
            imports=imports,
            resolver=resolver,
        )
    )
    return _deduplicate_interfaces(interfaces)


def _collect_router_contexts(tree: ast.AST) -> dict[str, _RouterContext]:
    routers: dict[str, _RouterContext] = {}
    for node in ast.walk(tree):
        if not isinstance(node, (ast.Assign, ast.AnnAssign)):
            continue

        targets: list[ast.expr] = []
        value: ast.expr | None = None
        if isinstance(node, ast.Assign):
            targets = list(node.targets)
            value = node.value
        else:
            targets = [node.target]
            value = node.value
        if value is None or not isinstance(value, ast.Call):
            continue

        constructor_name = _call_name(value.func)
        if constructor_name.endswith(("FastAPI", "APIRouter")):
            framework = "fastapi"
            prefix = _keyword_string(value, "prefix")
        elif constructor_name.endswith(("Flask", "Blueprint")):
            framework = "flask"
            prefix = _keyword_string(value, "url_prefix")
        else:
            continue

        for target in targets:
            if isinstance(target, ast.Name):
                routers[target.id] = _RouterContext(
                    framework=framework,
                    prefix=_normalize_path(prefix),
                )
    return routers


def _collect_include_prefixes(tree: ast.AST) -> dict[str, list[str]]:
    include_prefixes: dict[str, list[str]] = {}
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        func = node.func
        if not isinstance(func, ast.Attribute):
            continue

        router_name: str | None = None
        prefix = ""
        if func.attr == "include_router" and node.args and isinstance(node.args[0], ast.Name):
            router_name = node.args[0].id
            prefix = _keyword_string(node, "prefix")
        elif func.attr == "register_blueprint" and node.args and isinstance(node.args[0], ast.Name):
            router_name = node.args[0].id
            prefix = _keyword_string(node, "url_prefix")
        if router_name is None:
            continue
        include_prefixes.setdefault(router_name, []).append(_normalize_path(prefix))
    return include_prefixes


def _extract_interfaces_from_function(
    node: ast.FunctionDef | ast.AsyncFunctionDef,
    relative_file: str,
    module_name: str,
    routers: dict[str, _RouterContext],
    include_prefixes: dict[str, list[str]],
) -> list[InterfaceRecord]:
    interfaces: list[InterfaceRecord] = []
    auth_hint = _detect_auth_hint(node)

    for decorator in node.decorator_list:
        route_spec = _parse_route_decorator(decorator)
        if route_spec is None:
            continue

        owner_name, methods, route_path = route_spec
        router_context = routers.get(owner_name, _RouterContext(framework=_guess_framework(owner_name)))
        outer_prefixes = include_prefixes.get(owner_name, [""])
        effective_prefixes = [
            _join_paths(prefix, router_context.prefix)
            for prefix in outer_prefixes
        ] or [router_context.prefix]

        for method in methods:
            for prefix in effective_prefixes:
                final_path = _join_paths(prefix, route_path)
                interfaces.append(
                    InterfaceRecord(
                        interface_id=_build_interface_id(relative_file, node.lineno, method, final_path),
                        method=method,
                        path=final_path,
                        file_path=relative_file,
                        line=node.lineno,
                        name=node.name,
                        module=module_name,
                        framework=router_context.framework or None,
                        handler=node.name,
                        auth_hint=auth_hint,
                    )
                )
    return interfaces


def _extract_django_interfaces(
    *,
    tree: ast.AST,
    relative_file: str,
    module_name: str,
    imports: dict[str, str],
    resolver: _HandlerResolver,
) -> list[InterfaceRecord]:
    route_lists, route_aliases = _collect_route_collections(tree)
    router_registrations = _collect_router_registrations(tree)
    if "urlpatterns" not in route_lists and "urlpatterns" not in route_aliases:
        return []

    interfaces = _expand_route_collection(
        expr=ast.Name(id="urlpatterns"),
        prefix="",
        relative_file=relative_file,
        current_module=module_name,
        imports=imports,
        route_lists=route_lists,
        route_aliases=route_aliases,
        router_registrations=router_registrations,
        resolver=resolver,
        seen_names=set(),
    )
    return _deduplicate_interfaces(interfaces)


def _collect_route_collections(tree: ast.AST) -> tuple[dict[str, list[ast.expr]], dict[str, ast.expr]]:
    route_lists: dict[str, list[ast.expr]] = {}
    route_aliases: dict[str, ast.expr] = {}
    _walk_route_assignments(tree.body, route_lists, route_aliases)
    return route_lists, route_aliases


def _walk_route_assignments(
    statements: list[ast.stmt],
    route_lists: dict[str, list[ast.expr]],
    route_aliases: dict[str, ast.expr],
) -> None:
    for statement in statements:
        if isinstance(statement, ast.Assign):
            for target in statement.targets:
                _record_route_assignment(target, statement.value, route_lists, route_aliases)
        elif isinstance(statement, ast.AnnAssign):
            _record_route_assignment(statement.target, statement.value, route_lists, route_aliases)
        elif isinstance(statement, ast.AugAssign) and isinstance(statement.op, ast.Add):
            if isinstance(statement.target, ast.Name):
                fragments = _route_elements(statement.value)
                if fragments:
                    route_lists.setdefault(statement.target.id, []).extend(fragments)
        elif isinstance(statement, ast.If):
            _walk_route_assignments(statement.body, route_lists, route_aliases)
            _walk_route_assignments(statement.orelse, route_lists, route_aliases)
        elif isinstance(statement, ast.Try):
            _walk_route_assignments(statement.body, route_lists, route_aliases)
            _walk_route_assignments(statement.orelse, route_lists, route_aliases)
            _walk_route_assignments(statement.finalbody, route_lists, route_aliases)
            for handler in statement.handlers:
                _walk_route_assignments(handler.body, route_lists, route_aliases)


def _record_route_assignment(
    target: ast.expr,
    value: ast.expr | None,
    route_lists: dict[str, list[ast.expr]],
    route_aliases: dict[str, ast.expr],
) -> None:
    if value is None or not isinstance(target, ast.Name):
        return
    if target.id != "urlpatterns" and not target.id.endswith("urlpatterns"):
        return

    fragments = _route_elements(value)
    if fragments:
        route_lists.setdefault(target.id, [])
        if isinstance(value, ast.BinOp) and isinstance(value.op, ast.Add):
            route_lists[target.id].extend(fragments)
        else:
            route_lists[target.id] = fragments
        return

    if isinstance(value, ast.BinOp) and isinstance(value.op, ast.Add):
        if isinstance(value.left, ast.Name) and value.left.id == target.id:
            fragments = _route_elements(value.right)
            if fragments:
                route_lists.setdefault(target.id, []).extend(fragments)
                return
        if isinstance(value.right, ast.Name) and value.right.id == target.id:
            fragments = _route_elements(value.left)
            if fragments:
                route_lists.setdefault(target.id, []).extend(fragments)
                return

    route_aliases[target.id] = value


def _route_elements(expr: ast.expr) -> list[ast.expr]:
    if isinstance(expr, (ast.List, ast.Tuple)):
        return list(expr.elts)
    return []


def _collect_router_registrations(tree: ast.AST) -> dict[str, list[_RouterRegistration]]:
    routers: set[str] = set()
    registrations: dict[str, list[_RouterRegistration]] = {}

    for node in ast.walk(tree):
        if isinstance(node, (ast.Assign, ast.AnnAssign)):
            targets = node.targets if isinstance(node, ast.Assign) else [node.target]
            value = node.value
            if value is None or not isinstance(value, ast.Call):
                continue
            constructor_name = _call_name(value.func)
            if not constructor_name.endswith(("DefaultRouter", "SimpleRouter")):
                continue
            for target in targets:
                if isinstance(target, ast.Name):
                    routers.add(target.id)

    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        if not isinstance(node.func, ast.Attribute):
            continue
        if node.func.attr != "register":
            continue
        if not isinstance(node.func.value, ast.Name):
            continue
        router_name = node.func.value.id
        if router_name not in routers or len(node.args) < 2:
            continue

        prefix = _string_literal(node.args[0]) or ""
        basename = _keyword_string(node, "basename") or None
        registrations.setdefault(router_name, []).append(
            _RouterRegistration(
                prefix=_normalize_django_path(prefix, is_regex=False),
                view_expr=node.args[1],
                line=node.lineno,
                basename=basename,
            )
        )
    return registrations


def _expand_route_collection(
    *,
    expr: ast.expr,
    prefix: str,
    relative_file: str,
    current_module: str,
    imports: dict[str, str],
    route_lists: dict[str, list[ast.expr]],
    route_aliases: dict[str, ast.expr],
    router_registrations: dict[str, list[_RouterRegistration]],
    resolver: _HandlerResolver,
    seen_names: set[str],
) -> list[InterfaceRecord]:
    if isinstance(expr, ast.Name):
        if expr.id in seen_names:
            return []
        if expr.id in route_lists:
            next_seen = set(seen_names)
            next_seen.add(expr.id)
            interfaces: list[InterfaceRecord] = []
            for element in route_lists[expr.id]:
                interfaces.extend(
                    _expand_route_collection(
                        expr=element,
                        prefix=prefix,
                        relative_file=relative_file,
                        current_module=current_module,
                        imports=imports,
                        route_lists=route_lists,
                        route_aliases=route_aliases,
                        router_registrations=router_registrations,
                        resolver=resolver,
                        seen_names=next_seen,
                    )
                )
            return interfaces
        aliased = route_aliases.get(expr.id)
        if aliased is None:
            return []
        next_seen = set(seen_names)
        next_seen.add(expr.id)
        return _expand_route_collection(
            expr=aliased,
            prefix=prefix,
            relative_file=relative_file,
            current_module=current_module,
            imports=imports,
            route_lists=route_lists,
            route_aliases=route_aliases,
            router_registrations=router_registrations,
            resolver=resolver,
            seen_names=next_seen,
        )

    if isinstance(expr, (ast.List, ast.Tuple)):
        interfaces: list[InterfaceRecord] = []
        for element in expr.elts:
            interfaces.extend(
                _expand_route_collection(
                    expr=element,
                    prefix=prefix,
                    relative_file=relative_file,
                    current_module=current_module,
                    imports=imports,
                    route_lists=route_lists,
                    route_aliases=route_aliases,
                    router_registrations=router_registrations,
                    resolver=resolver,
                    seen_names=seen_names,
                )
            )
        return interfaces

    if isinstance(expr, ast.BinOp) and isinstance(expr.op, ast.Add):
        return _expand_route_collection(
            expr=expr.left,
            prefix=prefix,
            relative_file=relative_file,
            current_module=current_module,
            imports=imports,
            route_lists=route_lists,
            route_aliases=route_aliases,
            router_registrations=router_registrations,
            resolver=resolver,
            seen_names=seen_names,
        ) + _expand_route_collection(
            expr=expr.right,
            prefix=prefix,
            relative_file=relative_file,
            current_module=current_module,
            imports=imports,
            route_lists=route_lists,
            route_aliases=route_aliases,
            router_registrations=router_registrations,
            resolver=resolver,
            seen_names=seen_names,
        )

    if isinstance(expr, ast.Attribute) and expr.attr == "urls" and isinstance(expr.value, ast.Name):
        registrations = router_registrations.get(expr.value.id, [])
        return _expand_router_urls(
            registrations=registrations,
            prefix=prefix,
            relative_file=relative_file,
            current_module=current_module,
            imports=imports,
            resolver=resolver,
        )

    if not isinstance(expr, ast.Call):
        return []

    route_kind = _call_name(expr.func).split(".")[-1]
    if route_kind not in {"path", "re_path"}:
        return []
    if len(expr.args) < 2:
        return []

    route_fragment = _route_call_fragment(expr, is_regex=route_kind == "re_path")
    if route_fragment is None:
        return []
    full_path = _join_paths(prefix, route_fragment)
    target_expr = expr.args[1]

    if _is_include_call(target_expr):
        include_target = _extract_include_target(target_expr)
        if include_target is None:
            return []
        return _expand_route_collection(
            expr=include_target,
            prefix=full_path,
            relative_file=relative_file,
            current_module=current_module,
            imports=imports,
            route_lists=route_lists,
            route_aliases=route_aliases,
            router_registrations=router_registrations,
            resolver=resolver,
            seen_names=seen_names,
        )

    return _build_handler_interfaces(
        target_expr=target_expr,
        path=full_path,
        fallback_file=relative_file,
        fallback_module=current_module,
        imports=imports,
        resolver=resolver,
    )


def _expand_router_urls(
    *,
    registrations: list[_RouterRegistration],
    prefix: str,
    relative_file: str,
    current_module: str,
    imports: dict[str, str],
    resolver: _HandlerResolver,
) -> list[InterfaceRecord]:
    interfaces: list[InterfaceRecord] = []
    for registration in registrations:
        resolved_class = resolver.resolve_class(
            registration.view_expr,
            imports=imports,
            current_module=current_module,
            fallback_framework="drf",
        )
        if resolved_class is None:
            continue

        collection_path = _join_paths(prefix, registration.prefix)
        detail_path = _join_paths(collection_path, "{id}/")
        fallback_node = resolved_class.fallback_node()

        for method, handler_name in VIEWSET_COLLECTION_ROUTES:
            if resolved_class.allowed_http_methods and method.lower() not in resolved_class.allowed_http_methods:
                continue
            handler_node = resolved_class.method_nodes.get(handler_name) or fallback_node
            if handler_node is None:
                continue
            interfaces.append(
                _build_resolved_interface(
                    method=method,
                    path=collection_path,
                    file_path=resolved_class.file_path,
                    line=handler_node.lineno,
                    handler_name=f"{resolved_class.class_name}.{handler_node.name}",
                    module_name=resolved_class.module_name,
                    framework=resolved_class.framework,
                    auth_hint=_detect_auth_hint(handler_node),
                )
            )

        for method, handler_name in VIEWSET_DETAIL_ROUTES:
            if resolved_class.allowed_http_methods and method.lower() not in resolved_class.allowed_http_methods:
                continue
            handler_node = resolved_class.method_nodes.get(handler_name) or fallback_node
            if handler_node is None:
                continue
            interfaces.append(
                _build_resolved_interface(
                    method=method,
                    path=detail_path,
                    file_path=resolved_class.file_path,
                    line=handler_node.lineno,
                    handler_name=f"{resolved_class.class_name}.{handler_node.name}",
                    module_name=resolved_class.module_name,
                    framework=resolved_class.framework,
                    auth_hint=_detect_auth_hint(handler_node),
                )
            )

        for action in resolved_class.actions:
            action_prefix = detail_path if action.detail else collection_path
            action_path = _join_paths(action_prefix, action.path)
            for method in action.methods:
                interfaces.append(
                    _build_resolved_interface(
                        method=method,
                        path=action_path,
                        file_path=resolved_class.file_path,
                        line=action.line,
                        handler_name=f"{resolved_class.class_name}.{action.handler_name}",
                        module_name=resolved_class.module_name,
                        framework=resolved_class.framework,
                        auth_hint=action.auth_hint,
                    )
                )
    return interfaces


def _build_handler_interfaces(
    *,
    target_expr: ast.expr,
    path: str,
    fallback_file: str,
    fallback_module: str,
    imports: dict[str, str],
    resolver: _HandlerResolver,
) -> list[InterfaceRecord]:
    if isinstance(target_expr, ast.Lambda):
        return []

    if _is_as_view_call(target_expr):
        resolved_class = resolver.resolve_class(
            _as_view_target(target_expr),
            imports=imports,
            current_module=fallback_module,
            fallback_framework="drf",
        )
        if resolved_class is None:
            return []

        fallback_node = resolved_class.fallback_node()
        http_methods = [
            method.upper()
            for method in resolved_class.allowed_http_methods
            if method in HTTP_METHODS
        ]
        if not http_methods:
            http_methods = [
                name.upper()
                for name in sorted(resolved_class.method_nodes)
                if name in HTTP_METHODS
            ]
        if not http_methods:
            http_methods = ["GET"]

        interfaces: list[InterfaceRecord] = []
        for method in http_methods:
            handler_node = resolved_class.method_nodes.get(method.lower()) or fallback_node
            if handler_node is None:
                continue
            interfaces.append(
                _build_resolved_interface(
                    method=method,
                    path=path,
                    file_path=resolved_class.file_path,
                    line=handler_node.lineno,
                    handler_name=f"{resolved_class.class_name}.{handler_node.name}",
                    module_name=resolved_class.module_name,
                    framework=resolved_class.framework,
                    auth_hint=_detect_auth_hint(handler_node),
                )
            )
        return interfaces

    resolved_function = resolver.resolve_function(
        target_expr,
        imports=imports,
        current_module=fallback_module,
        fallback_framework="django",
    )
    if resolved_function is None:
        return []

    file_path, module_name, line, handler_name, auth_hint, methods = resolved_function
    return [
        _build_resolved_interface(
            method=method,
            path=path,
            file_path=file_path,
            line=line,
            handler_name=handler_name,
            module_name=module_name,
            framework="django",
            auth_hint=auth_hint,
        )
        for method in methods
    ]


def _build_resolved_interface(
    *,
    method: str,
    path: str,
    file_path: str,
    line: int,
    handler_name: str,
    module_name: str,
    framework: str | None,
    auth_hint: str | None,
) -> InterfaceRecord:
    return InterfaceRecord(
        interface_id=_build_interface_id(file_path, line, method, path),
        method=method,
        path=path,
        file_path=file_path,
        line=line,
        name=handler_name,
        module=module_name,
        framework=framework,
        handler=handler_name,
        auth_hint=auth_hint,
    )


def _parse_route_decorator(decorator: ast.expr) -> tuple[str, list[str], str] | None:
    if not isinstance(decorator, ast.Call):
        return None
    if not isinstance(decorator.func, ast.Attribute):
        return None

    owner_name = _expr_name(decorator.func.value)
    attr_name = decorator.func.attr.lower()
    route_path = _decorator_path(decorator)
    if owner_name is None or route_path is None:
        return None

    if attr_name in HTTP_METHODS:
        methods = [attr_name.upper()]
    elif attr_name in {"api_route", "route"}:
        methods = _decorator_methods(decorator) or ["GET"]
    else:
        return None
    return owner_name, methods, route_path


def _decorator_path(decorator: ast.Call) -> str | None:
    if decorator.args:
        literal = _string_literal(decorator.args[0])
        if literal is not None:
            return _normalize_path(literal)
    for keyword in decorator.keywords:
        if keyword.arg in {"path", "rule"}:
            literal = _string_literal(keyword.value)
            if literal is not None:
                return _normalize_path(literal)
    return None


def _decorator_methods(decorator: ast.Call) -> list[str]:
    for keyword in decorator.keywords:
        if keyword.arg != "methods":
            continue
        values = _string_sequence(keyword.value)
        return [value.upper() for value in values if value]
    return []


def _function_http_methods(node: ast.FunctionDef | ast.AsyncFunctionDef) -> list[str]:
    for decorator in node.decorator_list:
        name = _call_name(decorator).split(".")[-1].lower()
        if name != "api_view":
            continue
        if isinstance(decorator, ast.Call) and decorator.args:
            return [value.upper() for value in _string_sequence(decorator.args[0]) if value]
    return []


def _collect_action_routes(class_node: ast.ClassDef) -> list[_ActionRoute]:
    actions: list[_ActionRoute] = []
    for node in class_node.body:
        if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        for decorator in node.decorator_list:
            name = _call_name(decorator).split(".")[-1].lower()
            if name != "action" or not isinstance(decorator, ast.Call):
                continue
            methods = [value.upper() for value in _keyword_string_sequence(decorator, "methods")] or ["GET"]
            detail = _keyword_bool(decorator, "detail", default=False)
            url_path = _keyword_string(decorator, "url_path") or node.name.replace("_", "-")
            actions.append(
                _ActionRoute(
                    methods=methods,
                    detail=detail,
                    path=_normalize_django_path(url_path, is_regex=False),
                    line=node.lineno,
                    handler_name=node.name,
                    auth_hint=_detect_auth_hint(node),
                )
            )
    return actions


def _class_http_methods(class_node: ast.ClassDef) -> list[str]:
    for node in class_node.body:
        if not isinstance(node, (ast.Assign, ast.AnnAssign)):
            continue
        targets = node.targets if isinstance(node, ast.Assign) else [node.target]
        if not any(isinstance(target, ast.Name) and target.id == "http_method_names" for target in targets):
            continue
        values = _string_sequence(node.value) if node.value is not None else []
        return [value.lower() for value in values if value.lower() in HTTP_METHODS]
    return []


def _class_framework(class_node: ast.ClassDef, fallback_framework: str | None) -> str | None:
    base_names = [_call_name(base).lower() for base in class_node.bases]
    if any("viewset" in name or "apiview" in name or "genericapiview" in name for name in base_names):
        return "drf"
    if any(name.endswith("view") for name in base_names):
        return "django"
    return fallback_framework


def _keyword_string(call: ast.Call, keyword_name: str) -> str:
    for keyword in call.keywords:
        if keyword.arg == keyword_name:
            literal = _string_literal(keyword.value)
            if literal is not None:
                return literal
    return ""


def _keyword_string_sequence(call: ast.Call, keyword_name: str) -> list[str]:
    for keyword in call.keywords:
        if keyword.arg == keyword_name:
            return _string_sequence(keyword.value)
    return []


def _keyword_bool(call: ast.Call, keyword_name: str, default: bool = False) -> bool:
    for keyword in call.keywords:
        if keyword.arg == keyword_name and isinstance(keyword.value, ast.Constant):
            if isinstance(keyword.value.value, bool):
                return keyword.value.value
    return default


def _guess_framework(owner_name: str | None) -> str:
    if owner_name is None:
        return ""
    lowered = owner_name.lower()
    if "flask" in lowered or "blueprint" in lowered:
        return "flask"
    if "router" in lowered or "app" in lowered:
        return "fastapi"
    return ""


def _detect_auth_hint(node: ast.FunctionDef | ast.AsyncFunctionDef) -> str | None:
    hints: list[str] = []
    for decorator in node.decorator_list:
        name = _call_name(decorator).lower()
        if not name:
            continue
        if any(token in name for token in ("auth", "login_required", "jwt_required", "permission")):
            hints.append(name.split(".")[-1])

    defaults = list(node.args.defaults) + [item for item in node.args.kw_defaults if item is not None]
    for default in defaults:
        call_name = _call_name(default)
        if call_name.endswith("Depends"):
            hints.append("Depends")
            break

    unique_hints: list[str] = []
    for hint in hints:
        if hint and hint not in unique_hints:
            unique_hints.append(hint)
    if not unique_hints:
        return None
    return ", ".join(unique_hints)


def _is_ignored_python_path(path: Path, project_root: Path) -> bool:
    try:
        relative_parts = path.relative_to(project_root).parts
    except ValueError:
        relative_parts = path.parts
    if any(part in IGNORED_PATH_PARTS for part in relative_parts):
        return True
    if path.name in IGNORED_FILE_NAMES:
        return True
    if path.name.startswith("test_"):
        return True
    return False


def _deduplicate_interfaces(interfaces: list[InterfaceRecord]) -> list[InterfaceRecord]:
    deduplicated: list[InterfaceRecord] = []
    seen: set[tuple[str, str, str, int]] = set()
    for interface in sorted(
        interfaces,
        key=lambda item: (item.file_path, item.line, item.method, item.path),
    ):
        key = (interface.method, interface.path, interface.file_path, interface.line)
        if key in seen:
            continue
        seen.add(key)
        deduplicated.append(interface)
    return deduplicated


def _build_interface_id(relative_file: str, line: int, method: str, path: str) -> str:
    digest = hashlib.sha1(f"{relative_file}:{line}:{method}:{path}".encode("utf-8")).hexdigest()[:12]
    return f"iface-{digest}"


def _module_name(relative_file: str) -> str:
    path = Path(relative_file)
    parts = list(path.with_suffix("").parts)
    if parts and parts[-1] == "__init__":
        parts = parts[:-1]
    return ".".join(parts) if parts else path.stem


def _join_paths(*parts: str) -> str:
    cleaned_parts: list[str] = []
    keep_trailing = False
    for part in parts:
        normalized = _normalize_path(part)
        if not normalized or normalized == "/":
            keep_trailing = keep_trailing or normalized.endswith("/")
            continue
        keep_trailing = normalized.endswith("/")
        cleaned_parts.append(normalized.strip("/"))
    if not cleaned_parts:
        return "/"
    result = "/" + "/".join(segment for segment in cleaned_parts if segment)
    if keep_trailing and result != "/":
        return result + "/"
    return result


def _normalize_path(value: str | None) -> str:
    if value is None:
        return ""
    cleaned = str(value).strip()
    if not cleaned:
        return ""
    if cleaned == "/":
        return "/"
    keep_trailing = cleaned.endswith("/")
    normalized = "/" + cleaned.strip("/")
    if keep_trailing and normalized != "/":
        return normalized + "/"
    return normalized


def _normalize_django_path(value: str | None, *, is_regex: bool) -> str:
    if value is None:
        return ""
    cleaned = str(value).strip()
    if not cleaned:
        return ""

    if is_regex:
        cleaned = cleaned.lstrip("^").rstrip("$")
        cleaned = cleaned.replace("\\.", ".")
        cleaned = cleaned.replace("/?", "/")
        cleaned = re.sub(r"\(\?P<([a-zA-Z_][a-zA-Z0-9_]*)>[^)]+\)", r"{\1}", cleaned)
        cleaned = cleaned.replace(".*", "{value}")
    else:
        cleaned = re.sub(r"<(?:[^:>]+:)?([^>]+)>", r"{\1}", cleaned)

    if cleaned in {"", "/"}:
        return "/"
    return _normalize_path(cleaned)


def _call_name(node: ast.AST) -> str:
    if isinstance(node, ast.Call):
        return _call_name(node.func)
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Attribute):
        base = _call_name(node.value)
        return f"{base}.{node.attr}" if base else node.attr
    return ""


def _expr_name(node: ast.AST) -> str | None:
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Attribute):
        base = _expr_name(node.value)
        return f"{base}.{node.attr}" if base else node.attr
    return None


def _resolve_symbol_path(target_expr: ast.expr, imports: dict[str, str], current_module: str) -> str | None:
    expr_name = _expr_name(target_expr)
    if expr_name is None:
        return None
    parts = expr_name.split(".")
    mapped = imports.get(parts[0])
    if mapped:
        return ".".join([mapped] + parts[1:])
    if parts[0] in current_module.split("."):
        return expr_name
    return expr_name


def _collect_import_map(tree: ast.AST, module_name: str) -> dict[str, str]:
    imports: dict[str, str] = {}
    package_parts = module_name.split(".")[:-1]

    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                local_name = alias.asname or alias.name.split(".")[0]
                imports[local_name] = alias.name
        elif isinstance(node, ast.ImportFrom):
            if node.level <= 0:
                module_parts = node.module.split(".") if node.module else []
            else:
                base_parts = list(package_parts)
                if node.level > 1:
                    trim = min(len(base_parts), node.level - 1)
                    base_parts = base_parts[: len(base_parts) - trim]
                module_parts = base_parts + (node.module.split(".") if node.module else [])
            base_module = ".".join(part for part in module_parts if part)
            for alias in node.names:
                local_name = alias.asname or alias.name
                if alias.name == "*":
                    continue
                imports[local_name] = ".".join(part for part in [base_module, alias.name] if part)
    return imports


def _route_call_fragment(call: ast.Call, *, is_regex: bool) -> str | None:
    if not call.args:
        return None
    literal = _string_literal(call.args[0])
    if literal is None:
        return None
    return _normalize_django_path(literal, is_regex=is_regex)


def _is_include_call(node: ast.expr) -> bool:
    return isinstance(node, ast.Call) and _call_name(node.func).split(".")[-1] == "include"


def _extract_include_target(include_call: ast.expr) -> ast.expr | None:
    if not isinstance(include_call, ast.Call) or not include_call.args:
        return None
    target = include_call.args[0]
    if isinstance(target, (ast.Name, ast.Attribute, ast.List, ast.Tuple, ast.BinOp)):
        if isinstance(target, ast.Tuple) and target.elts:
            first = target.elts[0]
            if isinstance(first, (ast.Name, ast.Attribute, ast.List, ast.Tuple, ast.BinOp)):
                return first
        return target
    return None


def _is_as_view_call(node: ast.expr) -> bool:
    return isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == "as_view"


def _as_view_target(node: ast.expr) -> ast.expr:
    if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute):
        return node.func.value
    return node


def _string_literal(node: ast.AST) -> str | None:
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return node.value
    return None


def _string_sequence(node: ast.AST) -> list[str]:
    if isinstance(node, (ast.List, ast.Tuple, ast.Set)):
        values: list[str] = []
        for item in node.elts:
            literal = _string_literal(item)
            if literal is not None:
                values.append(literal)
        return values
    literal = _string_literal(node)
    return [literal] if literal is not None else []
