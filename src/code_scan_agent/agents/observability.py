"""Agent attempt logging helpers."""

from __future__ import annotations

import re
from dataclasses import dataclass, field, is_dataclass
from datetime import UTC, datetime
from pathlib import Path
from time import monotonic
from typing import Any

from code_scan_agent.models import AgentRunRecord, ArtifactModel, serialize_artifact
from code_scan_agent.storage import ArtifactStore

_FILENAME_SAFE_RE = re.compile(r"[^A-Za-z0-9_.-]+")


@dataclass(slots=True)
class AgentRunLogger:
    """Persist one scanner/verifier attempt under ``agent_runs/``."""

    artifact_store: ArtifactStore
    scan_dir: Path
    scan_id: str
    role: str
    agent_name: str
    model: str
    tool_profile: str
    allowed_tools: list[str]
    context: dict[str, Any]
    task_id: str | None = None
    attempt_id: str = field(init=False)
    started_at: str = field(init=False)
    context_path: Path = field(init=False)
    transcript_path: Path = field(init=False)
    metrics_path: Path = field(init=False)
    result_path: Path = field(init=False)
    llm_call_count: int = field(default=0, init=False)
    tool_call_count: int = field(default=0, init=False)
    prompt_tokens: int = field(default=0, init=False)
    completion_tokens: int = field(default=0, init=False)
    _call_counter: int = field(default=0, init=False)
    _started_monotonic: float = field(default=0.0, init=False)
    _stop_reason: str | None = field(default=None, init=False)
    _finished: bool = field(default=False, init=False)

    def __post_init__(self) -> None:
        self.scan_dir = Path(self.scan_dir).expanduser().resolve()
        self.started_at = _timestamp()
        self._started_monotonic = monotonic()

        role_dir = self._role_dir()
        role_dir.mkdir(parents=True, exist_ok=True)
        prefix = _sanitise_name(self.agent_name) or self.role
        self.attempt_id = f"attempt-{_next_attempt_number(role_dir, prefix):03d}"
        file_stem = f"{prefix}.{self.attempt_id}"

        self.context_path = role_dir / f"{file_stem}.context.json"
        self.transcript_path = role_dir / f"{file_stem}.transcript.jsonl"
        self.metrics_path = role_dir / f"{file_stem}.metrics.json"
        self.result_path = role_dir / f"{file_stem}.result.json"

        self.artifact_store.write_json(
            self.context_path,
            {
                "attempt_id": self.attempt_id,
                "scan_id": self.scan_id,
                "task_id": self.task_id,
                "role": self.role,
                "agent_name": self.agent_name,
                "model": self.model,
                "tool_profile": self.tool_profile,
                "allowed_tools": list(self.allowed_tools),
                "started_at": self.started_at,
                "transcript_path": self._relative_path(self.transcript_path),
                "metrics_path": self._relative_path(self.metrics_path),
                "result_path": self._relative_path(self.result_path),
                "input": _json_safe(self.context),
            },
        )
        self.artifact_store.touch_jsonl(self.transcript_path)
        self.log_event(
            "attempt_started",
            {
                "context_path": self._relative_path(self.context_path),
                "tool_profile": self.tool_profile,
                "allowed_tools": list(self.allowed_tools),
            },
        )

    def next_llm_call_id(self) -> str:
        self._call_counter += 1
        return f"llm-{self._call_counter:03d}"

    def log_event(self, event_type: str, payload: dict[str, Any] | None = None) -> None:
        self.artifact_store.append_jsonl(
            self.transcript_path,
            {
                "event_type": str(event_type).strip(),
                "created_at": _timestamp(),
                "attempt_id": self.attempt_id,
                "scan_id": self.scan_id,
                "task_id": self.task_id,
                "role": self.role,
                "agent_name": self.agent_name,
                "payload": _json_safe(payload or {}),
            },
        )

    def log_llm_request(
        self,
        *,
        call_id: str,
        provider_name: str,
        transport: str,
        request: dict[str, Any],
    ) -> None:
        self.llm_call_count = max(self.llm_call_count, self._call_counter)
        self.log_event(
            "llm_request",
            {
                "call_id": call_id,
                "provider": provider_name,
                "transport": transport,
                "model": self.model,
                "request": _json_safe(request),
            },
        )

    def log_llm_output(
        self,
        *,
        call_id: str,
        provider_name: str,
        transport: str,
        response: Any,
        latency_ms: int,
        usage: dict[str, int] | None = None,
        finish_reason: str | None = None,
        parsed_payload: Any = None,
        response_text: str | None = None,
        parse_error: str | None = None,
        tool_calls: list[dict[str, Any]] | None = None,
        tool_results: list[dict[str, Any]] | None = None,
    ) -> None:
        usage_payload = _json_safe(usage or {})
        self.prompt_tokens += _coerce_non_negative_int(
            usage_payload.get("prompt_tokens") or usage_payload.get("input_tokens")
        )
        self.completion_tokens += _coerce_non_negative_int(
            usage_payload.get("completion_tokens") or usage_payload.get("output_tokens")
        )

        tool_calls = [_json_safe(item) for item in tool_calls or []]
        tool_results = [_json_safe(item) for item in tool_results or []]
        self.tool_call_count += len(tool_calls)
        if finish_reason:
            self._stop_reason = finish_reason

        self.log_event(
            "llm_output",
            {
                "call_id": call_id,
                "provider": provider_name,
                "transport": transport,
                "model": self.model,
                "latency_ms": latency_ms,
                "finish_reason": finish_reason,
                "usage": usage_payload,
                "response_text": response_text,
                "parsed_payload": _json_safe(parsed_payload),
                "parse_error": parse_error,
                "raw_response": _json_safe(response),
            },
        )
        for tool_call in tool_calls:
            self.log_event("tool_call", {"call_id": call_id, **tool_call})
        for tool_result in tool_results:
            self.log_event("tool_result", {"call_id": call_id, **tool_result})

    def log_llm_error(
        self,
        *,
        call_id: str,
        provider_name: str,
        transport: str,
        error: Exception,
        latency_ms: int,
    ) -> None:
        self.log_event(
            "llm_error",
            {
                "call_id": call_id,
                "provider": provider_name,
                "transport": transport,
                "latency_ms": latency_ms,
                "error_type": type(error).__name__,
                "message": str(error),
            },
        )

    def finalize_success(
        self,
        result: Any,
        *,
        stop_reason: str | None = None,
        parse_success: bool = True,
    ) -> None:
        self._finalize(
            status="completed",
            result=result,
            error=None,
            stop_reason=stop_reason or self._stop_reason or "completed",
            parse_success=parse_success,
        )

    def finalize_failure(
        self,
        error: Exception,
        *,
        result: Any = None,
        stop_reason: str | None = None,
        parse_success: bool = False,
    ) -> None:
        self._finalize(
            status="failed",
            result=result,
            error=error,
            stop_reason=stop_reason or self._stop_reason or type(error).__name__,
            parse_success=parse_success,
        )

    def _finalize(
        self,
        *,
        status: str,
        result: Any,
        error: Exception | None,
        stop_reason: str,
        parse_success: bool,
    ) -> None:
        if self._finished:
            return
        self._finished = True
        finished_at = _timestamp()
        wall_time_ms = int(round((monotonic() - self._started_monotonic) * 1000))

        result_payload = {
            "attempt_id": self.attempt_id,
            "scan_id": self.scan_id,
            "task_id": self.task_id,
            "role": self.role,
            "agent_name": self.agent_name,
            "status": status,
            "started_at": self.started_at,
            "finished_at": finished_at,
            "result": _json_safe(result),
        }
        if error is not None:
            result_payload["error"] = {
                "type": type(error).__name__,
                "message": str(error),
            }
        self.artifact_store.write_json(self.result_path, result_payload)

        metrics_payload = {
            "attempt_id": self.attempt_id,
            "scan_id": self.scan_id,
            "task_id": self.task_id,
            "role": self.role,
            "agent_name": self.agent_name,
            "model": self.model,
            "status": status,
            "llm_call_count": self.llm_call_count,
            "tool_call_count": self.tool_call_count,
            "prompt_tokens": self.prompt_tokens,
            "completion_tokens": self.completion_tokens,
            "wall_time_ms": max(wall_time_ms, 0),
            "parse_success": bool(parse_success),
            "stop_reason": stop_reason,
            "context_path": self._relative_path(self.context_path),
            "transcript_path": self._relative_path(self.transcript_path),
            "result_path": self._relative_path(self.result_path),
        }
        self.artifact_store.write_json(self.metrics_path, metrics_payload)

        record = AgentRunRecord(
            scan_id=self.scan_id,
            role=self.role,  # type: ignore[arg-type]
            agent_name=self.agent_name,
            attempt_id=self.attempt_id,
            model=self.model,
            tool_profile=self.tool_profile,
            transcript_path=self._relative_path(self.transcript_path),
            started_at=self.started_at,
            task_id=self.task_id,
            allowed_tools=list(self.allowed_tools),
            status=status,  # type: ignore[arg-type]
            llm_call_count=self.llm_call_count,
            tool_call_count=self.tool_call_count,
            prompt_tokens=self.prompt_tokens,
            completion_tokens=self.completion_tokens,
            result_path=self._relative_path(self.result_path),
            finished_at=finished_at,
        )
        self.artifact_store.append_jsonl(self.scan_dir / "agent_runs" / "index.jsonl", record)

        self.log_event(
            "attempt_completed",
            {
                "status": status,
                "stop_reason": stop_reason,
                "parse_success": parse_success,
                "metrics_path": self._relative_path(self.metrics_path),
                "result_path": self._relative_path(self.result_path),
                "wall_time_ms": max(wall_time_ms, 0),
                "error": (
                    {
                        "type": type(error).__name__,
                        "message": str(error),
                    }
                    if error is not None
                    else None
                ),
            },
        )

    def _role_dir(self) -> Path:
        task_segment = self.task_id or "_scan"
        return self.scan_dir / "agent_runs" / task_segment / self.role

    def _relative_path(self, path: Path) -> str:
        return path.relative_to(self.scan_dir).as_posix()


def _next_attempt_number(role_dir: Path, prefix: str) -> int:
    pattern = re.compile(rf"^{re.escape(prefix)}\.attempt-(\d+)\.context\.json$")
    highest = 0
    for path in role_dir.glob(f"{prefix}.attempt-*.context.json"):
        match = pattern.match(path.name)
        if match is None:
            continue
        highest = max(highest, int(match.group(1)))
    return highest + 1


def _sanitise_name(value: str) -> str:
    cleaned = _FILENAME_SAFE_RE.sub("_", str(value).strip())
    return cleaned.strip("._")


def _coerce_non_negative_int(value: Any) -> int:
    try:
        number = int(value)
    except (TypeError, ValueError):
        return 0
    return max(number, 0)


def _timestamp() -> str:
    return datetime.now(UTC).isoformat().replace("+00:00", "Z")


def _json_safe(value: Any, *, _seen: set[int] | None = None, _depth: int = 0) -> Any:
    if value is None or isinstance(value, (str, int, float, bool)):
        return value

    if _depth >= 6:
        return repr(value)

    if _seen is None:
        _seen = set()
    value_id = id(value)
    if value_id in _seen:
        return "<recursive>"

    if isinstance(value, Path):
        return str(value)
    if isinstance(value, ArtifactModel):
        return serialize_artifact(value)
    if is_dataclass(value):
        return serialize_artifact(value)
    if isinstance(value, dict):
        _seen.add(value_id)
        return {
            str(key): _json_safe(item, _seen=_seen, _depth=_depth + 1)
            for key, item in value.items()
        }
    if isinstance(value, (list, tuple, set)):
        _seen.add(value_id)
        return [_json_safe(item, _seen=_seen, _depth=_depth + 1) for item in value]

    for method_name in ("model_dump", "to_dict", "dict"):
        method = getattr(value, method_name, None)
        if not callable(method):
            continue
        try:
            payload = method()
        except TypeError:
            continue
        return _json_safe(payload, _seen=_seen, _depth=_depth + 1)

    if hasattr(value, "__dict__"):
        _seen.add(value_id)
        return {
            key: _json_safe(item, _seen=_seen, _depth=_depth + 1)
            for key, item in vars(value).items()
            if not key.startswith("_")
        }

    return repr(value)
