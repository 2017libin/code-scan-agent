"""Verifier execution helpers for converting candidates into final findings."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from code_scan_agent.models import CandidateFinding, VerifiedFinding
from code_scan_agent.storage import ArtifactStore

from .observability import AgentRunLogger
from .providers import DecisionProvider


@dataclass(slots=True)
class VerifierExecutor:
    """Run the verifier role over aggregated candidates."""

    provider: DecisionProvider
    artifact_store: ArtifactStore | None = None
    prompt: str = (
        "你是 code-scan 的 verifier。"
        "你需要根据候选发现与证据索引输出最终裁决，只能返回 VerifierDecision 协议。"
    )

    def run(
        self,
        candidates: list[CandidateFinding],
        *,
        raw_finding_map: dict[str, dict[str, object]] | None = None,
        scan_dir: str | Path | None = None,
        task_id_by_interface: dict[str, str] | None = None,
    ) -> list[VerifiedFinding]:
        raw_finding_map = raw_finding_map or {}
        task_id_by_interface = task_id_by_interface or {}
        verified: list[VerifiedFinding] = []
        for candidate in candidates:
            raw_findings = [
                raw_finding_map[raw_finding_id]
                for raw_finding_id in candidate.raw_finding_ids
                if raw_finding_id in raw_finding_map
            ]
            logger = self._start_attempt_logger(
                candidate=candidate,
                raw_findings=raw_findings,
                scan_dir=scan_dir,
                task_id=task_id_by_interface.get(candidate.interface_id),
            )
            decision = None
            try:
                decision = self.provider.build_verifier_decision(
                    candidate=candidate,
                    raw_findings=raw_findings,
                    prompt=self.prompt,
                    logger=logger,
                )
            except Exception as exc:
                if logger is not None:
                    logger.finalize_failure(
                        exc,
                        result={"decision": decision} if decision is not None else None,
                        parse_success=decision is not None,
                    )
                raise
            if logger is not None:
                logger.finalize_success({"decision": decision})
            if decision.verdict == "discarded":
                continue
            verified.append(
                VerifiedFinding(
                    scan_id=candidate.scan_id,
                    interface_id=candidate.interface_id,
                    category=candidate.category,
                    verdict=decision.verdict,
                    final_severity=decision.final_severity,
                    confidence=decision.confidence,
                    title=decision.title,
                    summary=decision.summary,
                    evidence=list(candidate.evidence),
                    source_files=list(candidate.source_files),
                    recommendation=decision.recommendation,
                    evidence_ids=list(decision.evidence_ids or candidate.evidence_ids),
                    created_at=_timestamp(),
                )
            )
        return verified

    def _start_attempt_logger(
        self,
        *,
        candidate: CandidateFinding,
        raw_findings: list[dict[str, object]],
        scan_dir: str | Path | None,
        task_id: str | None,
    ) -> AgentRunLogger | None:
        if self.artifact_store is None or scan_dir is None:
            return None
        scan_id = str(candidate.scan_id).strip()
        if not scan_id:
            return None
        return AgentRunLogger(
            artifact_store=self.artifact_store,
            scan_dir=Path(scan_dir),
            scan_id=scan_id,
            task_id=task_id,
            role="verifier",
            agent_name="verifier",
            model=_resolve_provider_model(self.provider, "verifier_model", fallback="model"),
            tool_profile="verifier/default",
            allowed_tools=[],
            context={
                "candidate": candidate,
                "raw_findings": raw_findings,
                "prompt": self.prompt,
            },
        )


def _timestamp() -> str:
    from datetime import UTC, datetime

    return datetime.now(UTC).isoformat().replace("+00:00", "Z")


def _resolve_provider_model(
    provider: DecisionProvider,
    attribute: str,
    *,
    fallback: str | None = None,
) -> str:
    value = getattr(provider, attribute, None)
    cleaned = str(value or "").strip()
    if cleaned:
        return cleaned
    if fallback is not None:
        fallback_value = getattr(provider, fallback, None)
        fallback_cleaned = str(fallback_value or "").strip()
        if fallback_cleaned:
            return fallback_cleaned
    return "unknown"
