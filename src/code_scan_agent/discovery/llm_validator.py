"""LLM explanations for discovery runner/validator failures."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from code_scan_agent.models import InterfaceRecord, LlmValidationReport, ValidationReport

from .llm_client import DiscoveryLlmClient


@dataclass(slots=True)
class DiscoveryLlmValidator:
    """Structured LLM checks for generated/repaired discovery candidates."""

    llm_client: DiscoveryLlmClient

    def validate_candidate(
        self,
        *,
        scan_id: str,
        trigger: str,
        script_path: str,
        interfaces: list[InterfaceRecord],
        validation: ValidationReport,
        context_files: list[dict[str, Any]],
    ) -> LlmValidationReport:
        payload = self.llm_client.request_json(
            system_prompt=_build_candidate_validation_system_prompt(),
            user_payload={
                "scan_id": scan_id,
                "trigger": trigger,
                "script_path": script_path,
                "interfaces": [item.as_dict() for item in interfaces],
                "validation": validation.as_dict(),
                "context_files": context_files,
            },
            schema_name="discovery_candidate_validation",
            schema=_validation_schema(),
        )
        if not isinstance(payload, dict):
            raise RuntimeError("discovery candidate validation response must be a JSON object")
        return LlmValidationReport.from_dict(payload)

    def explain(
        self,
        *,
        scan_id: str,
        trigger: str,
        runner_error: str | None,
        validation: ValidationReport | None,
        script_path: str,
    ) -> LlmValidationReport:
        payload = self.llm_client.request_json(
            system_prompt=_build_validation_system_prompt(),
            user_payload={
                "scan_id": scan_id,
                "trigger": trigger,
                "script_path": script_path,
                "runner_error": runner_error,
                "validation": validation.as_dict() if validation is not None else None,
            },
            schema_name="discovery_validation",
            schema=_validation_schema(),
        )
        if not isinstance(payload, dict):
            raise RuntimeError("discovery validation response must be a JSON object")
        return LlmValidationReport.from_dict(payload)


def _build_validation_system_prompt() -> str:
    return (
        "You explain why a discovery script failed in code-scan.\n"
        "Return JSON only.\n"
        "Do not decide acceptance. Summarize likely causes and the best next action.\n"
    )


def _build_candidate_validation_system_prompt() -> str:
    return (
        "You are the secondary validator for code-scan discovery.\n"
        "Review the discovered interfaces, static validation metrics, and sampled source files.\n"
        "Return JSON only.\n"
        "Set needs_regeneration=true only when the candidate discovery result still looks unsafe to accept.\n"
        "Be conservative: do not reject unless there is a concrete mismatch, suspicious omission, or obvious over-reporting risk.\n"
    )


def _validation_schema() -> dict[str, Any]:
    return {
        "type": "object",
        "additionalProperties": False,
        "properties": {
            "verdict": {"type": "string"},
            "summary": {"type": "string"},
            "likely_causes": {"type": "array", "items": {"type": "string"}},
            "evidence": {"type": "array", "items": {"type": "string"}},
            "recommended_action": {"type": "string"},
            "needs_regeneration": {"type": "boolean"},
        },
        "required": ["verdict", "summary", "likely_causes", "evidence", "recommended_action"],
    }
