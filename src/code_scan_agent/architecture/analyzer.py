"""Static repository architecture analysis for the discovery phase."""

from __future__ import annotations

import ast
from dataclasses import dataclass
from pathlib import Path

from code_scan_agent.discovery.source_inspector import discover_interfaces_in_file, iter_python_files
from code_scan_agent.models import ArchitectureProfile


@dataclass(slots=True)
class ArchitectureAnalyzer:
    """Build a best-effort architecture profile from static source signals."""

    supported_languages: tuple[str, ...] = ("python",)
    max_evidence: int = 12

    def analyze(self, project_root: str | Path) -> ArchitectureProfile:
        resolved_root = Path(project_root).expanduser().resolve()
        python_files = iter_python_files(resolved_root)

        languages = ["python"] if python_files else []
        frameworks: list[str] = []
        route_styles: list[str] = []
        api_entrypoints: list[str] = []
        openapi_sources: list[str] = []
        service_roots: list[str] = []
        evidence: list[str] = []

        for file_path in python_files:
            relative_path = str(file_path.relative_to(resolved_root))
            try:
                text = file_path.read_text(encoding="utf-8")
                tree = ast.parse(text, filename=str(file_path))
            except (OSError, SyntaxError, UnicodeDecodeError):
                continue

            imports = _collect_imports(tree)
            if any(name.startswith("fastapi") for name in imports):
                _append_unique(frameworks, "fastapi")
                _append_unique(evidence, f"{relative_path}: imports fastapi")
            if any(name.startswith("flask") for name in imports):
                _append_unique(frameworks, "flask")
                _append_unique(evidence, f"{relative_path}: imports flask")
            if _has_django_signal(imports=imports, tree=tree):
                _append_unique(frameworks, "django")
                _append_unique(evidence, f"{relative_path}: django routing/config signal detected")
            if _has_drf_signal(imports=imports, tree=tree):
                _append_unique(frameworks, "drf")
                _append_unique(evidence, f"{relative_path}: drf router/api signal detected")

            if _has_django_route_patterns(tree):
                _append_unique(route_styles, "urlpatterns")
                if relative_path.endswith("urls.py"):
                    _append_unique(api_entrypoints, relative_path)
                    service_root = str(Path(relative_path).parent)
                    _append_unique(service_roots, "." if service_root == "." else service_root)
                    _append_unique(evidence, f"{relative_path}: urlpatterns detected")
            if _has_drf_router_registrations(tree):
                _append_unique(route_styles, "router")
                if relative_path.endswith("urls.py"):
                    _append_unique(api_entrypoints, relative_path)
                    service_root = str(Path(relative_path).parent)
                    _append_unique(service_roots, "." if service_root == "." else service_root)
                    _append_unique(evidence, f"{relative_path}: router.register detected")

            discovered = discover_interfaces_in_file(file_path, resolved_root)
            if discovered:
                if any(interface.framework in {"django", "drf"} for interface in discovered):
                    if relative_path.endswith("urls.py"):
                        _append_unique(route_styles, "urlpatterns")
                        _append_unique(api_entrypoints, relative_path)
                else:
                    _append_unique(route_styles, "decorator")
                    _append_unique(api_entrypoints, relative_path)
                service_root = str(Path(relative_path).parent)
                _append_unique(service_roots, "." if service_root == "." else service_root)
                _append_unique(evidence, f"{relative_path}:{discovered[0].line} route decorator detected")
                for interface in discovered:
                    if interface.framework:
                        _append_unique(frameworks, interface.framework)

        for pattern in ("openapi*.json", "openapi*.yaml", "swagger*.json", "swagger*.yaml"):
            for path in sorted(resolved_root.rglob(pattern)):
                if not path.is_file():
                    continue
                relative_path = str(path.relative_to(resolved_root))
                _append_unique(openapi_sources, relative_path)
                _append_unique(evidence, f"{relative_path}: OpenAPI artifact detected")

        confidence = _estimate_confidence(
            has_python=bool(python_files),
            has_framework=bool(frameworks),
            has_routes=bool(api_entrypoints),
            has_openapi=bool(openapi_sources),
        )

        return ArchitectureProfile(
            confidence=confidence,
            languages=languages,
            frameworks=frameworks,
            route_styles=route_styles,
            api_entrypoints=api_entrypoints,
            openapi_sources=openapi_sources,
            service_roots=service_roots,
            evidence=evidence[: self.max_evidence],
        )


def _collect_imports(tree: ast.AST) -> set[str]:
    imports: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                imports.add(alias.name)
        elif isinstance(node, ast.ImportFrom) and node.module:
            imports.add(node.module)
    return imports


def _has_django_signal(*, imports: set[str], tree: ast.AST) -> bool:
    if any(name.startswith("django") for name in imports):
        return True
    if _has_django_route_patterns(tree):
        return True
    for node in ast.walk(tree):
        if isinstance(node, (ast.Assign, ast.AnnAssign)):
            targets = node.targets if isinstance(node, ast.Assign) else [node.target]
            if any(isinstance(target, ast.Name) and target.id == "INSTALLED_APPS" for target in targets):
                return True
    return False


def _has_drf_signal(*, imports: set[str], tree: ast.AST) -> bool:
    if any(name.startswith("rest_framework") for name in imports):
        return True
    if _has_drf_router_registrations(tree):
        return True
    for node in ast.walk(tree):
        if isinstance(node, (ast.Assign, ast.AnnAssign)):
            targets = node.targets if isinstance(node, ast.Assign) else [node.target]
            if any(isinstance(target, ast.Name) and target.id == "REST_FRAMEWORK" for target in targets):
                return True
    return False


def _has_django_route_patterns(tree: ast.AST) -> bool:
    for node in ast.walk(tree):
        if isinstance(node, (ast.Assign, ast.AnnAssign)):
            targets = node.targets if isinstance(node, ast.Assign) else [node.target]
            if any(isinstance(target, ast.Name) and target.id.endswith("urlpatterns") for target in targets):
                return True
        if isinstance(node, ast.Call):
            name = _call_name(node.func).split(".")[-1]
            if name in {"path", "re_path", "include"}:
                return True
    return False


def _has_drf_router_registrations(tree: ast.AST) -> bool:
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        if _call_name(node.func).endswith(("DefaultRouter", "SimpleRouter")):
            return True
        if isinstance(node.func, ast.Attribute) and node.func.attr == "register":
            return True
    return False


def _call_name(node: ast.AST) -> str:
    if isinstance(node, ast.Call):
        return _call_name(node.func)
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Attribute):
        base = _call_name(node.value)
        return f"{base}.{node.attr}" if base else node.attr
    return ""


def _append_unique(target: list[str], value: str) -> None:
    if value and value not in target:
        target.append(value)


def _estimate_confidence(
    *,
    has_python: bool,
    has_framework: bool,
    has_routes: bool,
    has_openapi: bool,
) -> float:
    confidence = 0.0
    if has_python:
        confidence += 0.35
    if has_framework:
        confidence += 0.25
    if has_routes:
        confidence += 0.25
    if has_openapi:
        confidence += 0.15
    return min(1.0, round(confidence, 2))
