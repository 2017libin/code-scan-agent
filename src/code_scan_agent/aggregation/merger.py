"""Merge raw findings into candidate findings for verifier consumption."""

from __future__ import annotations

import hashlib
from dataclasses import dataclass

from code_scan_agent.models import CandidateFinding, RawFinding


@dataclass(slots=True)
class FindingAggregator:
    """Aggregate positive raw findings into stable candidate groups."""

    def aggregate(self, scan_id: str, raw_findings: list[RawFinding]) -> list[CandidateFinding]:
        grouped: dict[tuple[str, str, str], dict[str, object]] = {}

        for record in raw_findings:
            for finding in record.findings:
                verdict = str(finding.get("verdict") or "").strip()
                if verdict not in {"confirmed", "suspicious"}:
                    continue
                category = str(finding.get("category") or "").strip()
                title = str(finding.get("title") or "").strip()
                normalized_title = _normalize_title(title)
                key = (record.interface_id, category, normalized_title)
                bucket = grouped.setdefault(
                    key,
                    {
                        "scanner_ids": [],
                        "raw_finding_ids": [],
                        "evidence_ids": [],
                        "verdicts": [],
                        "evidence": [],
                        "source_files": [],
                        "title": title,
                        "summary": str(finding.get("summary") or "").strip() or None,
                        "severity": str(finding.get("severity") or "").strip() or None,
                    },
                )
                bucket["scanner_ids"] = _merge_strings(bucket["scanner_ids"], [record.scanner_id])
                bucket["raw_finding_ids"] = _merge_strings(
                    bucket["raw_finding_ids"],
                    [str(finding.get("raw_finding_id") or "").strip()],
                )
                bucket["evidence_ids"] = _merge_strings(
                    bucket["evidence_ids"],
                    _as_string_list(finding.get("evidence_ids")),
                )
                bucket["verdicts"] = _merge_strings(bucket["verdicts"], [verdict])
                bucket["evidence"] = _merge_strings(
                    bucket["evidence"],
                    _as_string_list(finding.get("evidence")),
                )
                bucket["source_files"] = _merge_strings(
                    bucket["source_files"],
                    _as_string_list(finding.get("source_files")),
                )
                if bucket["summary"] is None:
                    bucket["summary"] = str(finding.get("summary") or "").strip() or None
                if bucket["severity"] is None:
                    bucket["severity"] = str(finding.get("severity") or "").strip() or None

        candidates: list[CandidateFinding] = []
        for index, key in enumerate(sorted(grouped), start=1):
            interface_id, category, normalized_title = key
            bucket = grouped[key]
            raw_finding_ids = list(bucket["raw_finding_ids"])
            candidate_id = _build_candidate_id(scan_id, interface_id, category, normalized_title, index)
            candidates.append(
                CandidateFinding(
                    candidate_id=candidate_id,
                    scan_id=scan_id,
                    interface_id=interface_id,
                    category=category,
                    normalized_title=normalized_title,
                    scanner_ids=list(bucket["scanner_ids"]),
                    raw_finding_ids=raw_finding_ids,
                    evidence_ids=list(bucket["evidence_ids"]),
                    title=bucket["title"],
                    summary=bucket["summary"],
                    severity=bucket["severity"],
                    verdicts=list(bucket["verdicts"]),
                    evidence=list(bucket["evidence"]),
                    source_files=list(bucket["source_files"]),
                )
            )
        return candidates


def build_raw_finding_map(raw_findings: list[RawFinding]) -> dict[str, dict[str, object]]:
    """Flatten raw findings for verifier lookup."""

    result: dict[str, dict[str, object]] = {}
    for record in raw_findings:
        for finding in record.findings:
            raw_finding_id = str(finding.get("raw_finding_id") or "").strip()
            if raw_finding_id:
                result[raw_finding_id] = dict(finding)
    return result


def _build_candidate_id(
    scan_id: str,
    interface_id: str,
    category: str,
    normalized_title: str,
    ordinal: int,
) -> str:
    raw = f"{scan_id}:{interface_id}:{category}:{normalized_title}:{ordinal}"
    return f"cand-{hashlib.sha1(raw.encode('utf-8')).hexdigest()[:16]}"


def _normalize_title(value: str) -> str:
    cleaned = " ".join(value.lower().split())
    return cleaned or "untitled"


def _as_string_list(value: object) -> list[str]:
    if not isinstance(value, list):
        return []
    return [str(item).strip() for item in value if str(item).strip()]


def _merge_strings(existing: object, values: list[str]) -> list[str]:
    merged: list[str] = []
    seen: set[str] = set()
    for collection in (existing if isinstance(existing, list) else [], values):
        for value in collection:
            cleaned = str(value).strip()
            if not cleaned or cleaned in seen:
                continue
            seen.add(cleaned)
            merged.append(cleaned)
    return merged
