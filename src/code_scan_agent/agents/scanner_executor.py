"""Scanner execution helpers for converting facts into raw findings."""

from __future__ import annotations

import hashlib
from dataclasses import dataclass
from pathlib import Path

from code_scan_agent.models import RawFinding, ScannerDefinition, ScanTask, TaskFacts
from code_scan_agent.storage import ArtifactStore

from .observability import AgentRunLogger
from .providers import DecisionProvider


@dataclass(slots=True)
class ScannerExecutor:
    """Run one scanner against one task and emit a structured raw finding artifact."""

    provider: DecisionProvider
    artifact_store: ArtifactStore | None = None

    def run(
        self,
        *,
        task: ScanTask,
        facts: TaskFacts,
        scanner: ScannerDefinition,
        scan_id: str | None = None,
        scan_dir: str | Path | None = None,
    ) -> RawFinding:
        prompt = self._read_prompt(scanner.prompt_path)
        logger = self._start_attempt_logger(
            task=task,
            facts=facts,
            scanner=scanner,
            prompt=prompt,
            scan_id=scan_id,
            scan_dir=scan_dir,
        )
        decisions: list[object] | None = None
        try:
            decisions = self.provider.build_scanner_decisions(
                task=task,
                facts=facts,
                scanner=scanner,
                prompt=prompt,
                logger=logger,
            )
            evidence_by_id = {item.evidence_id: item for item in facts.evidence_refs}
            findings = [
                self._decision_to_payload(
                    task=task,
                    scanner=scanner,
                    facts=facts,
                    ordinal=index,
                    decision=decision,
                    evidence_by_id=evidence_by_id,
                )
                for index, decision in enumerate(decisions, start=1)
            ]
            evidence_ids = _deduplicate(
                [
                    *[item.evidence_id for item in facts.evidence_refs],
                    *[
                        evidence_id
                        for item in findings
                        for evidence_id in item.get("evidence_ids", [])
                        if isinstance(evidence_id, str)
                    ],
                ]
            )
            finding = RawFinding(
                task_id=task.task_id,
                interface_id=task.interface_id,
                scanner_id=scanner.scanner_id,
                findings=findings,
                based_on_facts=True,
                evidence_ids=evidence_ids,
                created_at=_timestamp(),
            )
        except Exception as exc:
            if logger is not None:
                logger.finalize_failure(
                    exc,
                    result=(
                        {
                            "decisions": decisions,
                        }
                        if decisions is not None
                        else None
                    ),
                    parse_success=decisions is not None,
                )
            raise

        if logger is not None:
            logger.finalize_success({"decisions": decisions})
        return finding

    @staticmethod
    def _read_prompt(prompt_path: str) -> str:
        frontmatter, body = _split_frontmatter(Path(prompt_path).read_text(encoding="utf-8"))
        del frontmatter
        return body.strip()

    def _decision_to_payload(
        self,
        *,
        task: ScanTask,
        scanner: ScannerDefinition,
        facts: TaskFacts,
        ordinal: int,
        decision: object,
        evidence_by_id: dict[str, object],
    ) -> dict[str, object]:
        from code_scan_agent.models import EvidenceRef, ScannerDecision

        if not isinstance(decision, ScannerDecision):
            raise TypeError("scanner decisions must be ScannerDecision instances")

        referenced_evidence = [
            evidence_by_id[evidence_id]
            for evidence_id in decision.referenced_evidence_ids
            if evidence_id in evidence_by_id
        ]
        if not referenced_evidence:
            referenced_evidence = list(evidence_by_id.values())

        evidence = _build_evidence_lines(referenced_evidence)
        source_files = _build_source_files(referenced_evidence, facts.relevant_files)
        severity = _infer_severity(decision.verdict, decision.title)
        raw_finding_id = _build_raw_finding_id(task.task_id, scanner.scanner_id, ordinal)
        recommendation = decision.follow_up or _default_recommendation(decision.category)

        return {
            "raw_finding_id": raw_finding_id,
            "category": decision.category,
            "verdict": decision.verdict,
            "title": decision.title,
            "severity": severity,
            "confidence": decision.confidence,
            "summary": decision.summary,
            "evidence": evidence,
            "source_files": source_files,
            "evidence_ids": [item.evidence_id for item in referenced_evidence],
            "rationale": list(decision.rationale),
            "recommendation": recommendation,
        }

    def _start_attempt_logger(
        self,
        *,
        task: ScanTask,
        facts: TaskFacts,
        scanner: ScannerDefinition,
        prompt: str,
        scan_id: str | None,
        scan_dir: str | Path | None,
    ) -> AgentRunLogger | None:
        if self.artifact_store is None or scan_dir is None or not str(scan_id or "").strip():
            return None
        return AgentRunLogger(
            artifact_store=self.artifact_store,
            scan_dir=Path(scan_dir),
            scan_id=str(scan_id).strip(),
            task_id=task.task_id,
            role="scanner",
            agent_name=scanner.scanner_id,
            model=_resolve_provider_model(self.provider, "model"),
            tool_profile="scanner/default",
            allowed_tools=[],
            context={
                "task": task,
                "facts": facts,
                "scanner": scanner,
                "prompt_path": scanner.prompt_path,
                "prompt": prompt,
            },
        )


def _split_frontmatter(text: str) -> tuple[dict[str, object], str]:
    if not text.startswith("---"):
        return {}, text
    lines = text.splitlines()
    try:
        delimiter_index = lines[1:].index("---") + 1
    except ValueError:
        return {}, text
    body = "\n".join(lines[delimiter_index + 1 :])
    return {}, body


def _build_raw_finding_id(task_id: str, scanner_id: str, ordinal: int) -> str:
    raw = f"{task_id}:{scanner_id}:{ordinal}"
    return f"raw-{hashlib.sha1(raw.encode('utf-8')).hexdigest()[:16]}"


def _build_evidence_lines(referenced_evidence: list[object]) -> list[str]:
    from code_scan_agent.models import EvidenceRef

    lines: list[str] = []
    for item in referenced_evidence:
        if not isinstance(item, EvidenceRef):
            continue
        lines.append(
            f"{item.reason} ({item.span.file_path}:{item.span.start_line}-{item.span.end_line})"
        )
    return _deduplicate(lines)


def _build_source_files(referenced_evidence: list[object], relevant_files: list[str]) -> list[str]:
    from code_scan_agent.models import EvidenceRef

    source_files = [
        f"{item.span.file_path}:{item.span.start_line}"
        for item in referenced_evidence
        if isinstance(item, EvidenceRef)
    ]
    if not source_files:
        source_files = list(relevant_files)
    return _deduplicate(source_files)


def _infer_severity(verdict: str, title: str) -> str:
    if verdict == "confirmed":
        return "high"
    if verdict == "suspicious":
        if "对象级授权" in title or "越权" in title:
            return "high"
        return "medium"
    if verdict == "insufficient_evidence":
        return "info"
    return "info"


def _default_recommendation(category: str) -> str:
    if category == "authorization":
        return "补充资源归属校验，并在服务层避免仅信任客户端传入的资源标识。"
    return "补充更明确的安全校验逻辑。"


def _deduplicate(values: list[str]) -> list[str]:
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
    from datetime import UTC, datetime

    return datetime.now(UTC).isoformat().replace("+00:00", "Z")


def _resolve_provider_model(provider: DecisionProvider, attribute: str) -> str:
    value = getattr(provider, attribute, None)
    cleaned = str(value or "").strip()
    return cleaned or "unknown"
