"""Generate candidate discovery scripts through a structured LLM call."""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from code_scan_agent.config import RepositoryLayout
from code_scan_agent.models import (
    ArchitectureProfile,
    DiscoveryGenerationRequest,
    ScriptCapability,
    ScriptMatch,
)

from .llm_client import DiscoveryLlmClient


@dataclass(slots=True)
class GeneratedDiscoveryScript:
    request: DiscoveryGenerationRequest
    script_match: ScriptMatch
    capability: ScriptCapability


@dataclass(slots=True)
class DiscoveryScriptGenerator:
    """Create a new discovery script candidate when no reusable script exists."""

    layout: RepositoryLayout
    llm_client: DiscoveryLlmClient

    def generate(
        self,
        *,
        scan_id: str,
        project_root: str | Path,
        architecture: ArchitectureProfile,
        attempt: int,
        trigger: str,
        context_files: list[dict[str, Any]],
    ) -> GeneratedDiscoveryScript:
        script_path = self.layout.generated_dir / "discovery" / scan_id / f"attempt-{attempt:03d}-discover_interfaces.py"
        meta_path = script_path.with_suffix(".meta.json")
        request = DiscoveryGenerationRequest(
            scan_id=scan_id,
            trigger=trigger,
            attempt=attempt,
            architecture_summary=_architecture_summary(architecture),
            target_contract=_target_contract(),
            context_files=context_files,
            output_script_path=str(script_path),
        )
        payload = self.llm_client.request_json(
            system_prompt=_build_generation_system_prompt(),
            user_payload=request.as_dict(),
            schema_name="discovery_generation",
            schema=_generation_schema(),
        )
        if not isinstance(payload, dict):
            raise RuntimeError("discovery generation response must be a JSON object")

        script_text = str(payload.get("script_text") or "").strip()
        if not script_text:
            raise RuntimeError("discovery generation response did not contain script_text")

        capability_payload = payload.get("meta")
        if not isinstance(capability_payload, dict):
            raise RuntimeError("discovery generation response did not contain meta")
        capability = ScriptCapability.from_dict(capability_payload)

        script_path.parent.mkdir(parents=True, exist_ok=True)
        script_path.write_text(_normalise_script_text(script_text), encoding="utf-8")
        meta_path.write_text(
            json.dumps(capability.as_dict(), ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )

        return GeneratedDiscoveryScript(
            request=request,
            script_match=_make_script_match(
                script_path=script_path,
                capability=capability,
                architecture=architecture,
                reason=str(payload.get("summary") or "generated discovery candidate"),
            ),
            capability=capability,
        )


def _build_generation_system_prompt() -> str:
    return (
        "You generate Python discovery scripts for code-scan.\n"
        "Return JSON only.\n"
        "The response must include script_text, meta, and summary.\n"
        "The generated script must:\n"
        "- accept --project-root and --interfaces arguments\n"
        "- write a JSON list of InterfaceRecord-like objects\n"
        "- prefer static source inspection over runtime execution\n"
        "- use Path.cwd()/src to import code_scan_agent helpers when needed\n"
        "- be deterministic and safe to re-run\n"
    )


def _generation_schema() -> dict[str, Any]:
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


def _architecture_summary(architecture: ArchitectureProfile) -> dict[str, Any]:
    return {
        "languages": list(architecture.languages),
        "frameworks": list(architecture.frameworks),
        "route_styles": list(architecture.route_styles),
        "api_entrypoints": list(architecture.api_entrypoints),
        "openapi_sources": list(architecture.openapi_sources),
    }


def _target_contract() -> dict[str, Any]:
    return {
        "entrypoint_args": ["--project-root", "--interfaces"],
        "output": "JSON list",
        "required_fields": ["interface_id", "method", "path", "file_path", "line"],
    }


def _normalise_script_text(script_text: str) -> str:
    stripped = script_text.strip()
    if not stripped.startswith("#!/"):
        stripped = "#!/usr/bin/env python3\n" + stripped
    if not stripped.endswith("\n"):
        stripped += "\n"
    return stripped


def _make_script_match(
    *,
    script_path: Path,
    capability: ScriptCapability,
    architecture: ArchitectureProfile,
    reason: str,
) -> ScriptMatch:
    matched_frameworks = [item for item in capability.frameworks if item in set(architecture.frameworks)]
    matched_route_styles = [item for item in capability.route_styles if item in set(architecture.route_styles)]
    confidence = 0.65
    if matched_frameworks:
        confidence += 0.15
    if matched_route_styles:
        confidence += 0.1
    return ScriptMatch(
        kind="discovery",
        path=str(script_path),
        confidence=min(1.0, round(confidence, 2)),
        reason=reason.strip() or "generated discovery candidate",
        source="generated",
        input_mode=capability.input_mode,
        matched_frameworks=matched_frameworks,
        matched_route_styles=matched_route_styles,
    )
