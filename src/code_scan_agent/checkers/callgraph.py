"""Minimal callgraph-oriented checker for per-interface context collection."""

from __future__ import annotations

import ast
from dataclasses import dataclass
from typing import Any

from code_scan_agent.models import CodeSpan, ScanTask

from .base import (
    BaseChecker,
    CheckerOutput,
    build_evidence_ref,
    iter_direct_call_names,
    read_source_span,
    resolve_handler_context,
)


@dataclass(slots=True)
class CallChainEntry:
    """A directly reachable function from the interface handler."""

    function_name: str
    span: CodeSpan
    source: str
    depth: int


@dataclass(slots=True)
class CallGraphChecker(BaseChecker):
    """Collect a shallow local call chain around a handler."""

    checker_id: str = "callgraph"
    max_depth: int = 1

    def run(self, task: ScanTask, project_root: str) -> CheckerOutput:
        context = resolve_handler_context(task, project_root)
        call_chain = collect_local_call_chain(context, max_depth=self.max_depth)

        evidence_refs = [
            build_evidence_ref(
                task.task_id,
                self.checker_id,
                "handler",
                context.span,
                "接口入口函数",
                context.source,
            )
        ]
        for entry in call_chain:
            evidence_refs.append(
                build_evidence_ref(
                    task.task_id,
                    self.checker_id,
                    "call_chain",
                    entry.span,
                    f"handler 直接调用的本地函数 {entry.function_name}",
                    entry.source,
                )
            )

        facts: dict[str, Any] = {
            "entry_function": context.function_name,
            "call_chain": [
                {
                    "function": entry.function_name,
                    "file_path": entry.span.file_path,
                    "start_line": entry.span.start_line,
                    "end_line": entry.span.end_line,
                    "depth": entry.depth,
                }
                for entry in call_chain
            ],
            "related_symbols": [context.function_name, *[entry.function_name for entry in call_chain]],
        }
        return {
            "facts": facts,
            "relevant_files": [context.relative_path],
            "evidence_refs": evidence_refs,
        }


def collect_local_call_chain(context: Any, max_depth: int = 1) -> list[CallChainEntry]:
    """Collect a shallow same-file call chain for the handler."""

    queue: list[tuple[ast.FunctionDef | ast.AsyncFunctionDef, int]] = [(context.function_node, 1)]
    visited: set[str] = {context.function_name}
    entries: list[CallChainEntry] = []

    while queue:
        current_node, depth = queue.pop(0)
        if depth > max_depth:
            continue
        for call_name in iter_direct_call_names(current_node):
            if call_name in visited:
                continue
            target = context.functions_by_name.get(call_name)
            if target is None:
                continue
            visited.add(call_name)
            span = CodeSpan(
                file_path=context.relative_path,
                start_line=target.lineno,
                end_line=getattr(target, "end_lineno", target.lineno),
            )
            source = read_source_span(
                context.project_root,
                span,
                source_lines=context.source_lines,
            )
            entries.append(
                CallChainEntry(
                    function_name=call_name,
                    span=span,
                    source=source,
                    depth=depth,
                )
            )
            queue.append((target, depth + 1))
    return entries
