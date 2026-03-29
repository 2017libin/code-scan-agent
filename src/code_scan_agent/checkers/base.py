"""Common protocols and helpers for checker-driven fact extraction."""

from __future__ import annotations

import ast
import hashlib
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Protocol, TypedDict

from code_scan_agent.models import CodeSpan, EvidenceRef, ScanTask, TaskFacts


class CheckerError(RuntimeError):
    """Raised when a checker cannot extract facts for a task."""


class CheckerOutput(TypedDict):
    facts: dict[str, Any]
    relevant_files: list[str]
    evidence_refs: list[EvidenceRef]


class BaseChecker(Protocol):
    """Protocol shared by all per-task fact extractors."""

    checker_id: str

    def run(self, task: ScanTask, project_root: str | Path) -> CheckerOutput:
        """Extract structured facts for a single scan task."""


@dataclass(slots=True)
class HandlerContext:
    """Resolved source context for a task's handler function."""

    project_root: Path
    absolute_path: Path
    relative_path: str
    tree: ast.AST
    function_node: ast.FunctionDef | ast.AsyncFunctionDef
    functions_by_name: dict[str, ast.FunctionDef | ast.AsyncFunctionDef]
    source_lines: list[str]
    span: CodeSpan
    source: str

    @property
    def function_name(self) -> str:
        return self.function_node.name


@dataclass(slots=True)
class CheckerRunner:
    """Run a small checker suite and merge its facts into one task artifact."""

    checkers: list[BaseChecker]
    checker_version: str = "checker-suite@v1"

    def run_for_task(self, task: ScanTask, project_root: str | Path) -> TaskFacts:
        merged_facts: dict[str, dict[str, Any]] = {}
        relevant_files: list[str] = []
        evidence_refs: list[EvidenceRef] = []

        for checker in self.checkers:
            output = checker.run(task, project_root)
            merged_facts[checker.checker_id] = dict(output.get("facts", {}))
            relevant_files.extend(output.get("relevant_files", []))
            evidence_refs.extend(output.get("evidence_refs", []))

        return TaskFacts(
            task_id=task.task_id,
            interface_id=task.interface_id,
            checker_version=self.checker_version,
            facts=merged_facts,
            relevant_files=_deduplicate_strings(relevant_files),
            evidence_refs=_deduplicate_evidence(evidence_refs),
            created_at=timestamp(),
        )


def timestamp() -> str:
    """Return the canonical UTC timestamp used by run artifacts."""

    return datetime.now(UTC).isoformat().replace("+00:00", "Z")


def build_evidence_id(task_id: str, checker_id: str, kind: str, span: CodeSpan) -> str:
    """Build a stable evidence identifier for a code span."""

    raw = f"{task_id}:{checker_id}:{kind}:{span.file_path}:{span.start_line}:{span.end_line}"
    return hashlib.sha1(raw.encode("utf-8")).hexdigest()[:16]


def build_evidence_ref(
    task_id: str,
    checker_id: str,
    kind: str,
    span: CodeSpan,
    reason: str,
    content: str,
) -> EvidenceRef:
    """Construct a structured evidence reference with a stable content hash."""

    return EvidenceRef(
        evidence_id=build_evidence_id(task_id, checker_id, kind, span),
        kind=kind,
        span=span,
        source=checker_id,
        reason=reason,
        content_hash=hashlib.sha1(content.encode("utf-8")).hexdigest(),
    )


def resolve_handler_context(task: ScanTask, project_root: str | Path) -> HandlerContext:
    """Resolve the handler function referenced by a scan task."""

    resolved_project_root = Path(project_root).expanduser().resolve()
    absolute_path = resolved_project_root / task.target.file_path
    try:
        source = absolute_path.read_text(encoding="utf-8")
    except OSError as exc:
        raise CheckerError(f"failed to read handler source: {task.target.file_path}") from exc

    try:
        tree = ast.parse(source, filename=str(absolute_path))
    except SyntaxError as exc:
        raise CheckerError(f"failed to parse handler source: {task.target.file_path}") from exc

    functions_by_name = {
        node.name: node
        for node in ast.walk(tree)
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
    }
    function_node = _find_handler_node(tree, task.target.line)
    if function_node is None:
        raise CheckerError(
            f"no handler function found for {task.target.file_path}:{task.target.line}"
        )

    source_lines = source.splitlines()
    span = CodeSpan(
        file_path=task.target.file_path,
        start_line=function_node.lineno,
        end_line=getattr(function_node, "end_lineno", function_node.lineno),
    )
    span_source = read_source_span(resolved_project_root, span, source_lines=source_lines)

    return HandlerContext(
        project_root=resolved_project_root,
        absolute_path=absolute_path,
        relative_path=task.target.file_path,
        tree=tree,
        function_node=function_node,
        functions_by_name=functions_by_name,
        source_lines=source_lines,
        span=span,
        source=span_source,
    )


def read_source_span(
    project_root: str | Path,
    span: CodeSpan,
    *,
    source_lines: list[str] | None = None,
) -> str:
    """Read and return the source text covered by a code span."""

    lines = source_lines
    if lines is None:
        absolute_path = Path(project_root).expanduser().resolve() / span.file_path
        lines = absolute_path.read_text(encoding="utf-8").splitlines()
    return "\n".join(lines[span.start_line - 1 : span.end_line])


def iter_direct_call_names(node: ast.FunctionDef | ast.AsyncFunctionDef) -> list[str]:
    """Collect direct local function call names from a function body."""

    call_names: list[str] = []
    seen: set[str] = set()
    for inner in ast.walk(node):
        if not isinstance(inner, ast.Call):
            continue
        name = _call_name(inner.func)
        if name is None or name in seen:
            continue
        seen.add(name)
        call_names.append(name)
    return call_names


def _find_handler_node(
    tree: ast.AST,
    line_number: int,
) -> ast.FunctionDef | ast.AsyncFunctionDef | None:
    exact_match: ast.FunctionDef | ast.AsyncFunctionDef | None = None
    enclosing_matches: list[ast.FunctionDef | ast.AsyncFunctionDef] = []
    for node in ast.walk(tree):
        if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        if node.lineno == line_number:
            exact_match = node
            break
        end_lineno = getattr(node, "end_lineno", node.lineno)
        if node.lineno <= line_number <= end_lineno:
            enclosing_matches.append(node)
    if exact_match is not None:
        return exact_match
    if not enclosing_matches:
        return None
    return min(
        enclosing_matches,
        key=lambda node: getattr(node, "end_lineno", node.lineno) - node.lineno,
    )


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


def _deduplicate_evidence(evidence_refs: list[EvidenceRef]) -> list[EvidenceRef]:
    ordered: list[EvidenceRef] = []
    seen: set[str] = set()
    for item in evidence_refs:
        if item.evidence_id in seen:
            continue
        seen.add(item.evidence_id)
        ordered.append(item)
    return ordered
