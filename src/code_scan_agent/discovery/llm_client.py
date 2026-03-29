"""Structured OpenAI JSON requests used by Discovery LLM helpers."""

from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Any


class DiscoveryLlmClientError(RuntimeError):
    """Raised when Discovery-specific LLM requests fail."""


@dataclass(slots=True)
class DiscoveryLlmClient:
    """Small structured-output wrapper around the shared OpenAI client."""

    client: Any
    model: str
    temperature: float = 0.1
    request_max_output_tokens: int = 3200

    def request_json(
        self,
        *,
        system_prompt: str,
        user_payload: dict[str, Any],
        schema_name: str,
        schema: dict[str, Any],
    ) -> dict[str, Any] | list[Any]:
        responses_api = getattr(self.client, "responses", None)
        create = getattr(responses_api, "create", None)
        if create is None:
            raise DiscoveryLlmClientError("openai client does not expose responses.create")

        try:
            response = create(
                model=self.model,
                instructions=system_prompt,
                input=json.dumps(user_payload, ensure_ascii=False, indent=2),
                temperature=self.temperature,
                max_output_tokens=self.request_max_output_tokens,
                text={
                    "format": {
                        "type": "json_schema",
                        "name": schema_name,
                        "schema": schema,
                        "strict": True,
                    }
                },
            )
        except Exception as exc:  # pragma: no cover - depends on runtime SDK errors
            raise DiscoveryLlmClientError(f"openai discovery request failed: {exc}") from exc

        payload = _extract_openai_response_payload(response)
        if payload is not None:
            return payload

        text = _extract_response_text(response)
        return _parse_json_document(text)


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


def _read_response_value(container: Any, key: str) -> Any:
    if isinstance(container, dict):
        return container.get(key)
    return getattr(container, key, None)


def _extract_response_text(response: Any) -> str:
    output_text = _read_response_value(response, "output_text")
    if isinstance(output_text, str) and output_text.strip():
        return output_text.strip()

    output = _read_response_value(response, "output")
    if isinstance(output, list):
        parts: list[str] = []
        for item in output:
            item_content = _read_response_value(item, "content")
            if not isinstance(item_content, list):
                continue
            for block in item_content:
                text = _read_response_value(block, "text")
                if isinstance(text, str) and text.strip():
                    parts.append(text.strip())
        if parts:
            return "\n".join(parts)

    raise DiscoveryLlmClientError("openai discovery response did not contain any structured payload")


def _parse_json_document(text: str) -> dict[str, Any] | list[Any]:
    cleaned = text.strip()
    try:
        payload = json.loads(cleaned)
    except json.JSONDecodeError as exc:
        raise DiscoveryLlmClientError(f"openai discovery response is not valid JSON: {exc}") from exc
    if not isinstance(payload, (dict, list)):
        raise DiscoveryLlmClientError("openai discovery response must be a JSON object or list")
    return payload
