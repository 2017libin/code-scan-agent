"""Repair failing discovery scripts through a structured LLM call."""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from code_scan_agent.config import RepositoryLayout
from code_scan_agent.models import (
    ArchitectureProfile,
    DiscoveryRepairRequest,
    ScriptCapability,
    ScriptMatch,
    ValidationReport,
)

from .generator import _architecture_summary, _make_script_match, _normalise_script_text, _target_contract
from .llm_client import DiscoveryLlmClient


@dataclass(slots=True)
class RepairedDiscoveryScript:
    request: DiscoveryRepairRequest
    script_match: ScriptMatch
    capability: ScriptCapability


@dataclass(slots=True)
class DiscoveryScriptRepairer:
    """Repair a previously selected discovery script after runner/validator failure."""

    layout: RepositoryLayout
    llm_client: DiscoveryLlmClient

    def repair(
        self,
        *,
        scan_id: str,
        project_root: str | Path,
        architecture: ArchitectureProfile,
        attempt: int,
        trigger: str,
        base_script_path: str | Path,
        runner_error: str | None,
        validation: ValidationReport | None,
        context_files: list[dict[str, Any]],
    ) -> RepairedDiscoveryScript:
        del project_root
        resolved_base_script_path = Path(base_script_path).expanduser().resolve()
        output_script_path = self.layout.generated_dir / "discovery" / scan_id / f"attempt-{attempt:03d}-discover_interfaces.py"
        meta_path = output_script_path.with_suffix(".meta.json")
        request = DiscoveryRepairRequest(
            scan_id=scan_id,
            trigger=trigger,
            attempt=attempt,
            base_script_path=str(resolved_base_script_path),
            base_script_digest=_hash_file(resolved_base_script_path),
            runner_error=runner_error,
            validation_summary=_validation_summary(validation),
            diff_examples=_validation_diff_examples(validation),
            context_files=context_files,
            output_script_path=str(output_script_path),
        )
        payload = self.llm_client.request_json(
            system_prompt=_build_repair_system_prompt(),
            user_payload={
                **request.as_dict(),
                "architecture_summary": _architecture_summary(architecture),
                "target_contract": _target_contract(),
                "base_script": _read_file(resolved_base_script_path),
            },
            schema_name="discovery_repair",
            schema=_repair_schema(),
        )
        if not isinstance(payload, dict):
            raise RuntimeError("discovery repair response must be a JSON object")

        script_text = str(payload.get("script_text") or "").strip()
        if not script_text:
            raise RuntimeError("discovery repair response did not contain script_text")

        capability_payload = payload.get("meta")
        if not isinstance(capability_payload, dict):
            raise RuntimeError("discovery repair response did not contain meta")
        capability = ScriptCapability.from_dict(capability_payload)

        output_script_path.parent.mkdir(parents=True, exist_ok=True)
        output_script_path.write_text(_normalise_script_text(script_text), encoding="utf-8")
        meta_path.write_text(
            json.dumps(capability.as_dict(), ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )

        return RepairedDiscoveryScript(
            request=request,
            script_match=_make_script_match(
                script_path=output_script_path,
                capability=capability,
                architecture=architecture,
                reason=str(payload.get("summary") or "repaired discovery candidate"),
            ),
            capability=capability,
        )


def _build_repair_system_prompt() -> str:
    return (
        "You repair Python discovery scripts for code-scan.\n"
        "Return JSON only.\n"
        "The response must include script_text, meta, and summary.\n"
        "Keep the script deterministic.\n"
        "Preserve the command-line contract: --project-root and --interfaces.\n"
        "Output must remain a JSON list of InterfaceRecord-like objects.\n"
    )


def _repair_schema() -> dict[str, Any]:
    return {
        "type": "object",
        "additionalProperties": False,
        "properties": {
            "script_text": {"type": "string"},
            "summary": {"type": "string"},
            "meta": {
                "type": "object",
                "additionalProperties": False,
                "properties": {
                    "kind": {"type": "string"},
                    "input_mode": {"type": "string"},
                    "languages": {"type": "array", "items": {"type": "string"}},
                    "frameworks": {"type": "array", "items": {"type": "string"}},
                    "route_styles": {"type": "array", "items": {"type": "string"}},
                },
                "required": ["kind", "input_mode", "languages", "frameworks", "route_styles"],
            },
        },
        "required": ["script_text", "summary", "meta"],
    }


def _hash_file(path: Path) -> str | None:
    try:
        payload = path.read_bytes()
    except OSError:
        return None
    return hashlib.sha256(payload).hexdigest()


def _read_file(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8")
    except OSError:
        return ""


def _validation_summary(validation: ValidationReport | None) -> dict[str, Any]:
    if validation is None:
        return {}
    return validation.as_dict()


def _validation_diff_examples(validation: ValidationReport | None) -> list[dict[str, Any]]:
    if validation is None:
        return []
    return [
        {
            "sampled_files": list(validation.sampled_files),
            "missing": validation.missing,
            "mismatched": validation.mismatched,
            "extra": validation.extra,
            "precision": validation.precision,
            "recall_hint": validation.recall_hint,
        }
    ]
