"""Minimal authorization-focused checker for the v1 pipeline."""

from __future__ import annotations

import ast
from dataclasses import dataclass
from typing import Any

from code_scan_agent.models import ScanTask

from .base import BaseChecker, CheckerOutput, build_evidence_ref, resolve_handler_context
from .callgraph import collect_local_call_chain

PRINCIPAL_TOKENS = {
    "actor",
    "current_user",
    "principal",
    "request.user",
    "session",
    "user",
}
OWNERSHIP_TOKENS = {
    "current_user.id",
    "owner_id",
    "request.user",
    "user_id == current_user",
}


@dataclass(slots=True)
class AuthChecker(BaseChecker):
    """Extract lightweight auth and ownership clues around a handler."""

    checker_id: str = "auth"
    call_chain_depth: int = 1

    def run(self, task: ScanTask, project_root: str) -> CheckerOutput:
        context = resolve_handler_context(task, project_root)
        call_chain = collect_local_call_chain(context, max_depth=self.call_chain_depth)

        dependency_providers = _dependency_providers(context.function_node)
        principal_parameters = _principal_parameters(context.function_node, dependency_providers)
        client_id_sources = _client_id_sources(context.function_node, principal_parameters)
        ownership_check_found = _ownership_check_found(context.source, call_chain)

        evidence_refs = [
            build_evidence_ref(
                task.task_id,
                self.checker_id,
                "handler_auth",
                context.span,
                "鉴权与主体信息的主要入口函数",
                context.source,
            )
        ]
        if dependency_providers:
            evidence_refs.append(
                build_evidence_ref(
                    task.task_id,
                    self.checker_id,
                    "principal_source",
                    context.span,
                    "函数参数中存在框架依赖注入形式的主体来源",
                    context.source,
                )
            )

        facts: dict[str, Any] = {
            "entry_function": context.function_name,
            "auth_middleware": dependency_providers,
            "principal_source": _principal_source(dependency_providers, principal_parameters),
            "principal_parameters": principal_parameters,
            "client_id_sources": client_id_sources,
            "ownership_check_found": ownership_check_found,
            "ownership_check_locations": _ownership_locations(call_chain) if ownership_check_found else [],
        }
        return {
            "facts": facts,
            "relevant_files": [context.relative_path],
            "evidence_refs": evidence_refs,
        }


def _dependency_providers(
    node: ast.FunctionDef | ast.AsyncFunctionDef,
) -> list[str]:
    providers: list[str] = []
    for argument, default in _iter_arguments_with_defaults(node):
        del argument
        if not isinstance(default, ast.Call):
            continue
        dependency_kind = _call_name(default.func)
        if dependency_kind not in {"Depends", "Security"}:
            continue
        provider_name = ""
        if default.args:
            provider_name = _call_name(default.args[0]) or ""
        providers.append(provider_name or dependency_kind)
    return _deduplicate_strings(providers)


def _principal_parameters(
    node: ast.FunctionDef | ast.AsyncFunctionDef,
    dependency_providers: list[str],
) -> list[str]:
    principals: list[str] = []
    dependency_names = set(dependency_providers)
    for argument, default in _iter_arguments_with_defaults(node):
        lowered = argument.arg.lower()
        if lowered in {"current_user", "principal", "session", "user", "actor"}:
            principals.append(argument.arg)
            continue
        if isinstance(default, ast.Call) and _call_name(default.func) in {"Depends", "Security"}:
            provider_name = _call_name(default.args[0]) if default.args else None
            if provider_name in dependency_names:
                principals.append(argument.arg)
    return _deduplicate_strings(principals)


def _client_id_sources(
    node: ast.FunctionDef | ast.AsyncFunctionDef,
    principal_parameters: list[str],
) -> list[str]:
    principal_names = {item.lower() for item in principal_parameters}
    sources: list[str] = []
    for argument in [*node.args.posonlyargs, *node.args.args, *node.args.kwonlyargs]:
        lowered = argument.arg.lower()
        if lowered in principal_names:
            continue
        if lowered == "id" or lowered.endswith("_id"):
            sources.append(argument.arg)
    return _deduplicate_strings(sources)


def _principal_source(dependency_providers: list[str], principal_parameters: list[str]) -> str | None:
    if dependency_providers and principal_parameters:
        return f"dependency:{dependency_providers[0]}->{principal_parameters[0]}"
    if dependency_providers:
        return f"dependency:{dependency_providers[0]}"
    if principal_parameters:
        return f"parameter:{principal_parameters[0]}"
    return None


def _ownership_check_found(handler_source: str, call_chain: list[Any]) -> bool:
    if _segment_has_ownership_marker(handler_source):
        return True
    return any(_segment_has_ownership_marker(entry.source) for entry in call_chain)


def _ownership_locations(call_chain: list[Any]) -> list[dict[str, int | str]]:
    locations: list[dict[str, int | str]] = []
    for entry in call_chain:
        if not _segment_has_ownership_marker(entry.source):
            continue
        locations.append(
            {
                "file_path": entry.span.file_path,
                "line": entry.span.start_line,
                "function": entry.function_name,
            }
        )
    return locations


def _segment_has_ownership_marker(source: str) -> bool:
    lowered = source.lower()
    has_identity_signal = any(token in lowered for token in PRINCIPAL_TOKENS)
    has_guard_signal = any(token in lowered for token in OWNERSHIP_TOKENS)
    has_condition = any(token in lowered for token in ("==", "filter(", "where(", "if "))
    return has_identity_signal and has_guard_signal and has_condition


def _iter_arguments_with_defaults(
    node: ast.FunctionDef | ast.AsyncFunctionDef,
) -> list[tuple[ast.arg, ast.expr]]:
    positional_args = [*node.args.posonlyargs, *node.args.args]
    positional_defaults: list[tuple[ast.arg, ast.expr]] = []
    if node.args.defaults:
        positional_defaults = list(zip(positional_args[-len(node.args.defaults) :], node.args.defaults))
    keyword_defaults = [
        (argument, default)
        for argument, default in zip(node.args.kwonlyargs, node.args.kw_defaults)
        if default is not None
    ]
    return [*positional_defaults, *keyword_defaults]


def _call_name(node: ast.expr) -> str | None:
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Attribute):
        return node.attr
    return None


def _deduplicate_strings(values: list[str]) -> list[str]:
    result: list[str] = []
    seen: set[str] = set()
    for value in values:
        cleaned = str(value).strip()
        if not cleaned or cleaned in seen:
            continue
        seen.add(cleaned)
        result.append(cleaned)
    return result
