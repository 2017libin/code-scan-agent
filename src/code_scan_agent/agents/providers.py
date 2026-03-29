"""Decision providers used by scanner and verifier executors."""

from __future__ import annotations

import json
import os
from dataclasses import dataclass
from datetime import UTC, datetime
from importlib import import_module
from time import monotonic
from typing import Any, Protocol

from code_scan_agent.config import LlmSettings
from code_scan_agent.models import (
    CandidateFinding,
    ModelValidationError,
    ScannerDecision,
    ScannerDefinition,
    ScanTask,
    TaskFacts,
    VerifierDecision,
    serialize_artifact,
)

from .observability import AgentRunLogger


class ProviderError(RuntimeError):
    """Raised when the configured decision provider cannot serve a request."""

    def __init__(
        self,
        message: str,
        *,
        category: str | None = None,
        retryable: bool | None = None,
    ) -> None:
        super().__init__(message)
        inferred_category, inferred_retryable = classify_provider_error(message)
        self.category = category or inferred_category
        self.retryable = inferred_retryable if retryable is None else retryable


class DecisionProvider(Protocol):
    """Minimal provider contract shared by scanner and verifier executors."""

    provider_name: str

    def build_scanner_decisions(
        self,
        *,
        task: ScanTask,
        facts: TaskFacts,
        scanner: ScannerDefinition,
        prompt: str,
        logger: AgentRunLogger | None = None,
    ) -> list[ScannerDecision]:
        """Return structured scanner decisions for one task."""

    def build_verifier_decision(
        self,
        *,
        candidate: CandidateFinding,
        raw_findings: list[dict[str, object]],
        prompt: str,
        logger: AgentRunLogger | None = None,
    ) -> VerifierDecision:
        """Return the final verifier decision for one candidate."""

    def run_preflight(
        self,
        *,
        models: list[str] | None = None,
        logger: AgentRunLogger | None = None,
    ) -> dict[str, Any]:
        """Run a minimal health check against the configured provider."""


@dataclass(slots=True)
class OpenAIDecisionProvider:
    """OpenAI-backed structured decision provider."""

    client: Any
    model: str
    verifier_model: str
    temperature: float = 0.1
    provider_name: str = "openai"
    request_max_output_tokens: int = 1400

    def build_scanner_decisions(
        self,
        *,
        task: ScanTask,
        facts: TaskFacts,
        scanner: ScannerDefinition,
        prompt: str,
        logger: AgentRunLogger | None = None,
    ) -> list[ScannerDecision]:
        payload = self._request_json(
            model=self.model,
            system_prompt=_build_scanner_system_prompt(prompt),
            user_payload={
                "task": serialize_artifact(task),
                "facts": serialize_artifact(facts),
                "scanner": serialize_artifact(scanner),
            },
            schema_name="scanner_decisions",
            schema=_scanner_decisions_schema(),
            logger=logger,
        )
        raw_decisions = payload.get("decisions", payload) if isinstance(payload, dict) else payload
        if not isinstance(raw_decisions, list):
            raise ProviderError("openai scanner response must contain a JSON list of decisions")
        raw_decisions = [_normalise_scanner_decision_payload(item) for item in raw_decisions]

        try:
            decisions = [ScannerDecision.from_dict(item) for item in raw_decisions]
        except ModelValidationError as exc:
            raise ProviderError(f"openai scanner decision is invalid: {exc}") from exc

        if not decisions:
            raise ProviderError("openai scanner response did not contain any decisions")
        return decisions

    def build_verifier_decision(
        self,
        *,
        candidate: CandidateFinding,
        raw_findings: list[dict[str, object]],
        prompt: str,
        logger: AgentRunLogger | None = None,
    ) -> VerifierDecision:
        payload = self._request_json(
            model=self.verifier_model,
            system_prompt=_build_verifier_system_prompt(prompt),
            user_payload={
                "candidate": serialize_artifact(candidate),
                "raw_findings": serialize_artifact(raw_findings),
            },
            schema_name="verifier_decision",
            schema=_verifier_decision_schema(),
            logger=logger,
        )
        raw_decision = payload.get("decision", payload) if isinstance(payload, dict) else payload
        if not isinstance(raw_decision, dict):
            raise ProviderError("openai verifier response must contain a JSON object")
        raw_decision = _normalise_verifier_decision_payload(raw_decision)

        try:
            return VerifierDecision.from_dict(raw_decision)
        except ModelValidationError as exc:
            raise ProviderError(f"openai verifier decision is invalid: {exc}") from exc

    def run_preflight(
        self,
        *,
        models: list[str] | None = None,
        logger: AgentRunLogger | None = None,
    ) -> dict[str, Any]:
        checked_models = _deduplicate_strings(models or [self.model, self.verifier_model])
        checked_at = _timestamp()
        for model in checked_models:
            payload = self._request_json(
                model=model,
                system_prompt=_build_preflight_system_prompt(),
                user_payload={
                    "purpose": "provider_preflight",
                    "expected_status": "ready",
                },
                schema_name="provider_preflight",
                schema=_provider_preflight_schema(),
                logger=logger,
                max_output_tokens=120,
            )
            raw_status = payload.get("status") if isinstance(payload, dict) else None
            status = str(raw_status or "").strip().lower()
            if status not in {"ready", "ok", "healthy"}:
                raise ProviderError(
                    f"openai preflight response reported non-ready status for model {model}: {raw_status!r}",
                    category="provider_schema",
                    retryable=False,
                )
        return {
            "provider": self.provider_name,
            "status": "passed",
            "models": checked_models,
            "checked_at": checked_at,
        }

    def _request_json(
        self,
        *,
        model: str,
        system_prompt: str,
        user_payload: dict[str, Any],
        schema_name: str,
        schema: dict[str, Any],
        logger: AgentRunLogger | None = None,
        max_output_tokens: int | None = None,
    ) -> dict[str, Any] | list[Any]:
        responses_api = getattr(self.client, "responses", None)
        create = getattr(responses_api, "create", None)
        if create is None:
            return self._request_json_via_chat_completions(
                model=model,
                system_prompt=system_prompt,
                user_payload=user_payload,
                logger=logger,
                max_output_tokens=max_output_tokens,
            )

        request_payload = {
            "model": model,
            "instructions": system_prompt,
            "input": json.dumps(user_payload, ensure_ascii=False, indent=2),
            "temperature": self.temperature,
            "max_output_tokens": max_output_tokens or self.request_max_output_tokens,
            "text": {
                "format": {
                    "type": "json_schema",
                    "name": schema_name,
                    "schema": schema,
                    "strict": True,
                }
            },
        }
        call_id = logger.next_llm_call_id() if logger is not None else "llm-000"
        if logger is not None:
            logger.log_llm_request(
                call_id=call_id,
                provider_name=self.provider_name,
                transport="responses",
                request=request_payload,
            )

        started = monotonic()
        try:
            response = create(**request_payload)
        except Exception as exc:  # pragma: no cover - depends on runtime SDK errors
            latency_ms = _elapsed_ms(started)
            if logger is not None:
                logger.log_llm_error(
                    call_id=call_id,
                    provider_name=self.provider_name,
                    transport="responses",
                    error=exc,
                    latency_ms=latency_ms,
                )
            if self._supports_chat_completions_fallback():
                if logger is not None:
                    logger.log_event(
                        "llm_fallback",
                        {
                            "call_id": call_id,
                            "from_transport": "responses",
                            "to_transport": "chat_completions",
                            "reason": str(exc),
                        },
                    )
                return self._request_json_via_chat_completions(
                    model=model,
                    system_prompt=system_prompt,
                    user_payload=user_payload,
                    logger=logger,
                    max_output_tokens=max_output_tokens,
                )
            raise ProviderError(f"openai request failed: {exc}") from exc

        latency_ms = _elapsed_ms(started)
        usage = _extract_usage(response)
        finish_reason = _extract_finish_reason(response)
        tool_calls, tool_results = _extract_tool_events(response)
        response_text: str | None = None
        try:
            payload = _extract_openai_response_payload(response)
            if payload is None:
                response_text = _extract_response_text(response, provider_name=self.provider_name)
                payload = _parse_json_document(response_text, provider_name=self.provider_name)
        except ProviderError as exc:
            if logger is not None:
                logger.log_llm_output(
                    call_id=call_id,
                    provider_name=self.provider_name,
                    transport="responses",
                    response=response,
                    latency_ms=latency_ms,
                    usage=usage,
                    finish_reason=finish_reason,
                    response_text=response_text,
                    parse_error=str(exc),
                    tool_calls=tool_calls,
                    tool_results=tool_results,
                )
            if self._supports_chat_completions_fallback():
                if logger is not None:
                    logger.log_event(
                        "llm_fallback",
                        {
                            "call_id": call_id,
                            "from_transport": "responses",
                            "to_transport": "chat_completions",
                            "reason": str(exc),
                        },
                    )
                return self._request_json_via_chat_completions(
                    model=model,
                    system_prompt=system_prompt,
                    user_payload=user_payload,
                    logger=logger,
                    max_output_tokens=max_output_tokens,
                )
            raise exc

        if logger is not None:
            logger.log_llm_output(
                call_id=call_id,
                provider_name=self.provider_name,
                transport="responses",
                response=response,
                latency_ms=latency_ms,
                usage=usage,
                finish_reason=finish_reason,
                parsed_payload=payload,
                response_text=response_text,
                tool_calls=tool_calls,
                tool_results=tool_results,
            )
        return payload

    def _request_json_via_chat_completions(
        self,
        *,
        model: str,
        system_prompt: str,
        user_payload: dict[str, Any],
        logger: AgentRunLogger | None = None,
        max_output_tokens: int | None = None,
    ) -> dict[str, Any] | list[Any]:
        chat_api = getattr(self.client, "chat", None)
        completions_api = getattr(chat_api, "completions", None)
        create = getattr(completions_api, "create", None)
        if create is None:
            raise ProviderError("openai client does not expose chat.completions.create")

        request_payload = {
            "model": model,
            "max_tokens": max_output_tokens or self.request_max_output_tokens,
            "temperature": self.temperature,
            "messages": [
                {"role": "system", "content": system_prompt},
                {
                    "role": "user",
                    "content": json.dumps(user_payload, ensure_ascii=False, indent=2),
                },
            ],
        }
        call_id = logger.next_llm_call_id() if logger is not None else "llm-000"
        if logger is not None:
            logger.log_llm_request(
                call_id=call_id,
                provider_name=self.provider_name,
                transport="chat_completions",
                request=request_payload,
            )

        started = monotonic()
        try:
            response = create(**request_payload)
        except Exception as exc:  # pragma: no cover - depends on runtime SDK errors
            if logger is not None:
                logger.log_llm_error(
                    call_id=call_id,
                    provider_name=self.provider_name,
                    transport="chat_completions",
                    error=exc,
                    latency_ms=_elapsed_ms(started),
                )
            raise ProviderError(f"openai request failed: {exc}") from exc

        latency_ms = _elapsed_ms(started)
        usage = _extract_usage(response)
        finish_reason = _extract_finish_reason(response)
        tool_calls, tool_results = _extract_tool_events(response)
        response_text: str | None = None
        try:
            payload = _extract_openai_response_payload(response)
            if payload is None:
                response_text = _extract_response_text(response, provider_name=self.provider_name)
                payload = _parse_json_document(response_text, provider_name=self.provider_name)
        except ProviderError as exc:
            if logger is not None:
                logger.log_llm_output(
                    call_id=call_id,
                    provider_name=self.provider_name,
                    transport="chat_completions",
                    response=response,
                    latency_ms=latency_ms,
                    usage=usage,
                    finish_reason=finish_reason,
                    response_text=response_text,
                    parse_error=str(exc),
                    tool_calls=tool_calls,
                    tool_results=tool_results,
                )
            raise

        if logger is not None:
            logger.log_llm_output(
                call_id=call_id,
                provider_name=self.provider_name,
                transport="chat_completions",
                response=response,
                latency_ms=latency_ms,
                usage=usage,
                finish_reason=finish_reason,
                parsed_payload=payload,
                response_text=response_text,
                tool_calls=tool_calls,
                tool_results=tool_results,
            )
        return payload

    def _supports_chat_completions_fallback(self) -> bool:
        chat_api = getattr(self.client, "chat", None)
        completions_api = getattr(chat_api, "completions", None)
        return callable(getattr(completions_api, "create", None))


def build_decision_provider(settings: LlmSettings) -> DecisionProvider:
    """Instantiate the configured decision provider."""

    cleaned = str(settings.provider).strip().lower()
    if cleaned == "mock":
        raise ProviderError("llm.provider=mock has been removed; only openai is supported")
    if cleaned == "anthropic":
        raise ProviderError("llm.provider=anthropic has been removed; only openai is supported")
    if cleaned == "dashscope":
        raise ProviderError(
            "llm.provider=dashscope has been removed; use provider=openai with llm.base_url"
        )
    if cleaned != "openai":
        raise ProviderError(f"unsupported llm.provider: {settings.provider}; only openai is supported")
    return _build_openai_provider(settings)


def _build_openai_provider(settings: LlmSettings) -> DecisionProvider:
    api_key = _resolve_openai_api_key(settings)
    if api_key is None:
        raise ProviderError("openai provider requires llm.api_key or OPENAI_API_KEY")

    try:
        openai = import_module("openai")
    except ModuleNotFoundError:
        raise ProviderError("openai provider requires optional dependency 'openai'") from None

    client_factory = getattr(openai, "OpenAI", None)
    if client_factory is None:
        raise ProviderError("openai package does not expose OpenAI client")

    kwargs: dict[str, Any] = {"api_key": api_key}
    if settings.base_url:
        kwargs["base_url"] = settings.base_url

    try:
        client = client_factory(**kwargs)
    except Exception as exc:  # pragma: no cover - depends on runtime SDK errors
        raise ProviderError(f"failed to initialize openai client: {exc}") from exc

    return OpenAIDecisionProvider(
        client=client,
        model=settings.model,
        verifier_model=settings.verifier_model,
        temperature=settings.temperature,
    )


def _build_scanner_system_prompt(prompt: str) -> str:
    return (
        "You are the scanner decision backend for code-scan.\n"
        "Read the scanner instructions and the structured JSON payload.\n"
        "Return JSON only. Do not use markdown fences.\n"
        "The top-level response must be {\"decisions\": [ScannerDecision, ...]}.\n"
        "Each ScannerDecision must include: verdict, category, title, summary, "
        "confidence, referenced_evidence_ids, rationale, follow_up.\n"
        "Allowed verdict values: confirmed, suspicious, none, insufficient_evidence.\n"
        "\n"
        "Scanner prompt:\n"
        f"{prompt.strip()}"
    )


def _build_verifier_system_prompt(prompt: str) -> str:
    return (
        "You are the verifier decision backend for code-scan.\n"
        "Read the verifier instructions and the structured JSON payload.\n"
        "Return JSON only. Do not use markdown fences.\n"
        "The top-level response must be {\"decision\": VerifierDecision}.\n"
        "Each VerifierDecision must include: verdict, final_severity, confidence, "
        "title, summary, recommendation, evidence_ids, disagreement_note.\n"
        "Allowed verdict values: confirmed, discarded, needs_review.\n"
        "\n"
        "Verifier prompt:\n"
        f"{prompt.strip()}"
    )


def _build_preflight_system_prompt() -> str:
    return (
        "You are the provider preflight check for code-scan.\n"
        "Return JSON only. Do not use markdown fences.\n"
        'The response must be {"status": "ready"} when the model can serve structured output.\n'
    )


def _resolve_openai_api_key(settings: LlmSettings) -> str | None:
    explicit = str(settings.api_key or "").strip()
    if explicit:
        return explicit
    from_env = str(os.environ.get("OPENAI_API_KEY") or "").strip()
    return from_env or None


def _extract_openai_response_payload(response: Any) -> dict[str, Any] | list[Any] | None:
    for candidate in (
        _coerce_json_payload(_read_response_value(response, "output_parsed")),
        _coerce_json_payload(_read_response_value(response, "parsed")),
    ):
        if candidate is not None:
            return candidate

    output = _read_response_value(response, "output")
    if isinstance(output, list):
        for item in output:
            parsed = _extract_openai_content_payload(item)
            if parsed is not None:
                return parsed

    content = _read_response_value(response, "content")
    if isinstance(content, list):
        parsed = _extract_openai_content_payload({"content": content})
        if parsed is not None:
            return parsed

    choices = _read_response_value(response, "choices")
    if isinstance(choices, list):
        parsed = _extract_openai_choice_payload(choices)
        if parsed is not None:
            return parsed

    direct_payload = _coerce_json_payload(response)
    if direct_payload is not None and _looks_like_decision_payload(direct_payload):
        return direct_payload

    return None


def _extract_openai_content_payload(value: Any) -> dict[str, Any] | list[Any] | None:
    content = _read_response_value(value, "content")
    if not isinstance(content, list):
        return None

    for block in content:
        for key in ("parsed", "json"):
            candidate = _coerce_json_payload(_read_response_value(block, key))
            if candidate is not None:
                return candidate

        text_value = _read_response_value(block, "text")
        candidate = _coerce_json_payload(text_value)
        if candidate is not None:
            return candidate

        if text_value is not None and not isinstance(text_value, str):
            nested_candidate = _coerce_json_payload(_read_response_value(text_value, "value"))
            if nested_candidate is not None:
                return nested_candidate

    return None


def _extract_openai_choice_payload(choices: list[Any]) -> dict[str, Any] | list[Any] | None:
    for choice in choices:
        message = _read_response_value(choice, "message")
        if message is None:
            continue

        for key in ("parsed", "json"):
            candidate = _coerce_json_payload(_read_response_value(message, key))
            if candidate is not None:
                return candidate

        content = _read_response_value(message, "content")
        if isinstance(content, list):
            candidate = _extract_openai_content_payload({"content": content})
            if candidate is not None:
                return candidate

    return None


def _coerce_json_payload(value: Any) -> dict[str, Any] | list[Any] | None:
    if isinstance(value, (dict, list)):
        return value

    for method_name in ("model_dump", "to_dict"):
        method = getattr(value, method_name, None)
        if callable(method):
            try:
                payload = method()
            except TypeError:
                continue
            if isinstance(payload, (dict, list)):
                return payload
    return None


def _looks_like_decision_payload(value: dict[str, Any] | list[Any]) -> bool:
    if isinstance(value, list):
        return True

    keys = set(value)
    if keys.intersection({"decision", "decisions"}):
        return True
    return bool(keys.intersection({"verdict", "final_severity", "category", "title", "summary"}))


def _read_response_value(container: Any, key: str) -> Any:
    if isinstance(container, dict):
        return container.get(key)
    return getattr(container, key, None)


def _extract_response_text(response: Any, *, provider_name: str = "openai") -> str:
    if isinstance(response, str):
        cleaned = response.strip()
        if cleaned:
            return cleaned

    output_text = _read_response_value(response, "output_text")
    if isinstance(output_text, str) and output_text.strip():
        return output_text.strip()

    content = response.get("content") if isinstance(response, dict) else getattr(response, "content", None)
    if isinstance(content, str):
        cleaned = content.strip()
        if cleaned:
            return cleaned

    if isinstance(content, list):
        parts = _extract_text_parts(content)
        if parts:
            return "\n".join(parts)

    output = _read_response_value(response, "output")
    if isinstance(output, list):
        parts: list[str] = []
        for item in output:
            item_content = _read_response_value(item, "content")
            if isinstance(item_content, list):
                parts.extend(_extract_text_parts(item_content))
        if parts:
            return "\n".join(parts)

    choices = _read_response_value(response, "choices")
    if isinstance(choices, list):
        parts = _extract_choice_text_parts(choices)
        if parts:
            return "\n".join(parts)

    text = response.get("text") if isinstance(response, dict) else getattr(response, "text", None)
    if isinstance(text, str) and text.strip():
        return text.strip()
    text_value = _extract_text_value(text)
    if text_value:
        return text_value

    raise ProviderError(f"{provider_name} response did not contain any text content")


def _extract_text_parts(blocks: list[Any]) -> list[str]:
    parts: list[str] = []
    for block in blocks:
        if isinstance(block, str):
            cleaned = block.strip()
            if cleaned:
                parts.append(cleaned)
            continue
        block_type = _read_response_value(block, "type")
        text = _read_response_value(block, "text")
        extracted = _extract_text_value(text)
        if extracted and (block_type in {"text", "output_text", "message"} or not block_type):
            parts.append(extracted)
            continue
        if block_type not in {"text", "output_text", "message"} and block_type:
            continue
        block_value = _extract_text_value(block)
        if block_value:
            parts.append(block_value)
    return parts


def _extract_choice_text_parts(choices: list[Any]) -> list[str]:
    parts: list[str] = []
    for choice in choices:
        message = _read_response_value(choice, "message")
        if message is None:
            continue

        content = _read_response_value(message, "content")
        if isinstance(content, str) and content.strip():
            parts.append(content.strip())
            continue
        if isinstance(content, list):
            parts.extend(_extract_text_parts(content))

    return parts


def _extract_text_value(value: Any) -> str | None:
    if isinstance(value, str):
        cleaned = value.strip()
        return cleaned or None
    if isinstance(value, list):
        parts = _extract_text_parts(value)
        if parts:
            return "\n".join(parts)
        return None
    for key in ("value", "text", "content", "output_text"):
        candidate = _read_response_value(value, key)
        if candidate is value:
            continue
        extracted = _extract_text_value(candidate)
        if extracted:
            return extracted
    return None


def _extract_usage(response: Any) -> dict[str, int]:
    usage = _read_response_value(response, "usage")
    if usage is None:
        return {}

    prompt_tokens = _first_int(
        _read_response_value(usage, "prompt_tokens"),
        _read_response_value(usage, "input_tokens"),
    )
    completion_tokens = _first_int(
        _read_response_value(usage, "completion_tokens"),
        _read_response_value(usage, "output_tokens"),
    )
    total_tokens = _first_int(_read_response_value(usage, "total_tokens"))

    payload: dict[str, int] = {}
    if prompt_tokens is not None:
        payload["prompt_tokens"] = prompt_tokens
    if completion_tokens is not None:
        payload["completion_tokens"] = completion_tokens
    if total_tokens is not None:
        payload["total_tokens"] = total_tokens
    return payload


def _extract_finish_reason(response: Any) -> str | None:
    direct = _read_response_value(response, "finish_reason")
    if isinstance(direct, str) and direct.strip():
        return direct.strip()

    status = _read_response_value(response, "status")
    if isinstance(status, str) and status.strip():
        return status.strip()

    choices = _read_response_value(response, "choices")
    if isinstance(choices, list):
        for choice in choices:
            finish_reason = _read_response_value(choice, "finish_reason")
            if isinstance(finish_reason, str) and finish_reason.strip():
                return finish_reason.strip()

    output = _read_response_value(response, "output")
    if isinstance(output, list):
        for item in output:
            item_status = _read_response_value(item, "status")
            if isinstance(item_status, str) and item_status.strip():
                return item_status.strip()
            item_type = _read_response_value(item, "type")
            if isinstance(item_type, str) and item_type.strip():
                return item_type.strip()
    return None


def _extract_tool_events(response: Any) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    tool_calls: list[dict[str, Any]] = []
    tool_results: list[dict[str, Any]] = []

    output = _read_response_value(response, "output")
    if isinstance(output, list):
        for item in output:
            _collect_tool_events_from_container(item, tool_calls, tool_results)

    content = _read_response_value(response, "content")
    if isinstance(content, list):
        _collect_tool_events_from_blocks(content, tool_calls, tool_results)

    choices = _read_response_value(response, "choices")
    if isinstance(choices, list):
        for choice in choices:
            message = _read_response_value(choice, "message")
            if message is None:
                continue
            _collect_tool_events_from_container(message, tool_calls, tool_results)
            message_tool_calls = _read_response_value(message, "tool_calls")
            if isinstance(message_tool_calls, list):
                for item in message_tool_calls:
                    entry = _normalise_tool_call(item)
                    if entry is not None:
                        tool_calls.append(entry)

    return tool_calls, tool_results


def _collect_tool_events_from_container(
    container: Any,
    tool_calls: list[dict[str, Any]],
    tool_results: list[dict[str, Any]],
) -> None:
    entry = _normalise_tool_event(container)
    if entry is not None:
        if entry["event_type"] == "tool_call":
            tool_calls.append(entry["payload"])
        else:
            tool_results.append(entry["payload"])

    content = _read_response_value(container, "content")
    if isinstance(content, list):
        _collect_tool_events_from_blocks(content, tool_calls, tool_results)


def _collect_tool_events_from_blocks(
    blocks: list[Any],
    tool_calls: list[dict[str, Any]],
    tool_results: list[dict[str, Any]],
) -> None:
    for block in blocks:
        entry = _normalise_tool_event(block)
        if entry is None:
            continue
        if entry["event_type"] == "tool_call":
            tool_calls.append(entry["payload"])
        else:
            tool_results.append(entry["payload"])


def _normalise_tool_event(container: Any) -> dict[str, Any] | None:
    block_type = str(_read_response_value(container, "type") or "").strip()
    if block_type in {"function_call", "tool_call"}:
        payload = _normalise_tool_call(container)
        if payload is None:
            return None
        return {"event_type": "tool_call", "payload": payload}

    if block_type in {"function_call_output", "tool_result"}:
        payload = _normalise_tool_result(container)
        if payload is None:
            return None
        return {"event_type": "tool_result", "payload": payload}
    return None


def _normalise_tool_call(container: Any) -> dict[str, Any] | None:
    name = _read_response_value(container, "name")
    function = _read_response_value(container, "function")
    if name is None and function is not None:
        name = _read_response_value(function, "name")
    cleaned_name = str(name or "").strip()
    if not cleaned_name:
        return None

    arguments = _read_response_value(container, "arguments")
    if arguments is None and function is not None:
        arguments = _read_response_value(function, "arguments")

    payload: dict[str, Any] = {"name": cleaned_name}
    call_id = _read_response_value(container, "call_id") or _read_response_value(container, "id")
    if call_id is not None and str(call_id).strip():
        payload["tool_call_id"] = str(call_id).strip()
    if arguments is not None:
        payload["arguments"] = arguments
    return payload


def _normalise_tool_result(container: Any) -> dict[str, Any] | None:
    payload: dict[str, Any] = {}
    call_id = _read_response_value(container, "call_id") or _read_response_value(container, "id")
    if call_id is not None and str(call_id).strip():
        payload["tool_call_id"] = str(call_id).strip()

    output = _read_response_value(container, "output")
    if output is None:
        output = _read_response_value(container, "content")
    if output is not None:
        payload["output"] = output

    name = _read_response_value(container, "name")
    if name is not None and str(name).strip():
        payload["name"] = str(name).strip()
    if not payload:
        return None
    return payload


def _first_int(*values: Any) -> int | None:
    for value in values:
        try:
            return max(int(value), 0)
        except (TypeError, ValueError):
            continue
    return None


def _elapsed_ms(started: float) -> int:
    return max(int(round((monotonic() - started) * 1000)), 0)


def _parse_json_document(text: str, *, provider_name: str = "openai") -> dict[str, Any] | list[Any]:
    candidates: list[str] = []
    cleaned = text.strip()
    if cleaned:
        candidates.append(cleaned)
    unfenced = _strip_code_fence(cleaned)
    if unfenced and unfenced not in candidates:
        candidates.append(unfenced)

    for candidate in candidates:
        try:
            parsed = json.loads(candidate)
        except json.JSONDecodeError:
            continue
        if isinstance(parsed, (dict, list)):
            return parsed

    for opening, closing in (("{", "}"), ("[", "]")):
        start = unfenced.find(opening)
        end = unfenced.rfind(closing)
        if start < 0 or end <= start:
            continue
        snippet = unfenced[start : end + 1]
        try:
            parsed = json.loads(snippet)
        except json.JSONDecodeError:
            continue
        if isinstance(parsed, (dict, list)):
            return parsed

    raise ProviderError(f"{provider_name} response did not contain valid JSON")


def _scanner_decisions_schema() -> dict[str, Any]:
    return {
        "type": "object",
        "additionalProperties": False,
        "properties": {
            "decisions": {
                "type": "array",
                "items": {
                    "type": "object",
                    "additionalProperties": False,
                    "properties": {
                        "verdict": {
                            "type": "string",
                            "enum": ["confirmed", "suspicious", "none", "insufficient_evidence"],
                        },
                        "category": {"type": "string"},
                        "title": {"type": "string"},
                        "summary": {"type": "string"},
                        "confidence": {"type": "string"},
                        "referenced_evidence_ids": {
                            "type": "array",
                            "items": {"type": "string"},
                        },
                        "rationale": {
                            "type": "array",
                            "items": {"type": "string"},
                        },
                        "follow_up": {
                            "type": ["string", "null"],
                        },
                    },
                    "required": [
                        "verdict",
                        "category",
                        "title",
                        "summary",
                        "confidence",
                        "referenced_evidence_ids",
                        "rationale",
                        "follow_up",
                    ],
                },
            }
        },
        "required": ["decisions"],
    }


def _verifier_decision_schema() -> dict[str, Any]:
    return {
        "type": "object",
        "additionalProperties": False,
        "properties": {
            "decision": {
                "type": "object",
                "additionalProperties": False,
                "properties": {
                    "verdict": {
                        "type": "string",
                        "enum": ["confirmed", "discarded", "needs_review"],
                    },
                    "final_severity": {
                        "type": "string",
                        "enum": ["info", "low", "medium", "high", "critical"],
                    },
                    "confidence": {"type": "string"},
                    "title": {"type": "string"},
                    "summary": {"type": "string"},
                    "recommendation": {"type": "string"},
                    "evidence_ids": {
                        "type": "array",
                        "items": {"type": "string"},
                    },
                    "disagreement_note": {
                        "type": ["string", "null"],
                    },
                },
                "required": [
                    "verdict",
                    "final_severity",
                    "confidence",
                    "title",
                    "summary",
                    "recommendation",
                    "evidence_ids",
                    "disagreement_note",
                ],
            }
        },
        "required": ["decision"],
    }


def _provider_preflight_schema() -> dict[str, Any]:
    return {
        "type": "object",
        "additionalProperties": False,
        "properties": {
            "status": {
                "type": "string",
                "enum": ["ready", "ok", "healthy"],
            }
        },
        "required": ["status"],
    }


def _strip_code_fence(text: str) -> str:
    lines = text.splitlines()
    if len(lines) >= 2 and lines[0].startswith("```") and lines[-1].strip() == "```":
        return "\n".join(lines[1:-1]).strip()
    return text


def _normalise_scanner_decision_payload(value: Any) -> Any:
    if not isinstance(value, dict):
        return value

    payload = dict(value)
    payload["referenced_evidence_ids"] = _coerce_string_sequence(payload.get("referenced_evidence_ids"))
    payload["rationale"] = _coerce_string_sequence(payload.get("rationale"))
    return payload


def _normalise_verifier_decision_payload(value: Any) -> Any:
    if not isinstance(value, dict):
        return value

    payload = dict(value)
    payload["evidence_ids"] = _coerce_string_sequence(payload.get("evidence_ids"))
    return payload


def _coerce_string_sequence(value: Any) -> list[str]:
    if value is None:
        return []
    if isinstance(value, list):
        result: list[str] = []
        for item in value:
            cleaned = str(item).strip()
            if cleaned:
                result.append(cleaned)
        return result
    if isinstance(value, tuple):
        return _coerce_string_sequence(list(value))
    cleaned = str(value).strip()
    if not cleaned:
        return []
    return [cleaned]


def classify_provider_error(error: Exception | str) -> tuple[str, bool]:
    message = str(error).strip().lower()
    if not message:
        return "provider_request", False

    if any(
        token in message
        for token in (
            "allocationquota",
            "insufficient_quota",
            "quota",
            "billing",
            "free tier",
            "credit balance",
        )
    ):
        return "provider_quota", False

    if any(
        token in message
        for token in (
            "did not contain valid json",
            "did not contain any text content",
            "must contain a json",
            "decision is invalid",
            "response must contain",
            "non-ready status",
            "expected a sequence",
        )
    ):
        return "provider_schema", False

    if any(
        token in message
        for token in (
            "timed out",
            "timeout",
            "connection error",
            "connection reset",
            "server disconnected",
            "temporary failure",
            "temporarily unavailable",
            "rate limit",
        )
    ):
        return "provider_network", True

    if any(
        token in message
        for token in (
            "api key",
            "unauthorized",
            "forbidden",
            "authentication",
            "requires llm.api_key",
            "failed to initialize openai client",
            "does not expose",
            "optional dependency",
            "base_url",
        )
    ):
        return "provider_configuration", False

    return "provider_request", False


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


def _timestamp() -> str:
    return datetime.now(UTC).isoformat().replace("+00:00", "Z")
