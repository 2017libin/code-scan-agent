"""Reusable discovery-script resolution."""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path

from code_scan_agent.config import RepositoryLayout
from code_scan_agent.models import ArchitectureProfile, ScriptCapability, ScriptMatch


@dataclass(slots=True)
class DiscoveryScriptResolver:
    """Pick the best reusable discovery script for the current architecture profile."""

    layout: RepositoryLayout

    def resolve(self, project_root: str | Path, architecture: ArchitectureProfile) -> ScriptMatch:
        candidates = self._collect_candidates(project_root=project_root, architecture=architecture)
        if not candidates:
            raise FileNotFoundError("no reusable discovery script found")
        return max(
            candidates,
            key=lambda item: (item.confidence, 1 if item.source == "scripts" else 0, item.path),
        )

    def _collect_candidates(
        self,
        project_root: str | Path,
        architecture: ArchitectureProfile,
    ) -> list[ScriptMatch]:
        candidates: list[ScriptMatch] = []
        resolved_project_root = Path(project_root).expanduser().resolve()
        search_roots = [
            (self.layout.scripts_dir, "scripts"),
            (resolved_project_root / "scripts", "project"),
            (resolved_project_root / "tools", "project"),
            (resolved_project_root / "bin", "project"),
            (self.layout.generated_dir, "generated"),
        ]
        for root, source in search_roots:
            if not root.exists():
                continue
            pattern = root.rglob("*.py") if source == "generated" else root.glob("*.py")
            for script_path in sorted(pattern):
                match = self._score_candidate(
                    script_path=script_path.resolve(),
                    source=source,
                    architecture=architecture,
                )
                if match.confidence > 0.0:
                    candidates.append(match)
        return candidates

    def _score_candidate(
        self,
        script_path: Path,
        source: str,
        architecture: ArchitectureProfile,
    ) -> ScriptMatch:
        capability = self._load_capability(script_path)
        matched_frameworks = _ordered_intersection(capability.frameworks if capability else [], architecture.frameworks)
        matched_route_styles = _ordered_intersection(
            capability.route_styles if capability else [],
            architecture.route_styles,
        )

        confidence = 0.0
        reasons: list[str] = []
        input_mode: str | None = None

        if capability is not None:
            confidence += 0.35
            input_mode = capability.input_mode
            reasons.append("capability metadata present")
            if _has_overlap(capability.languages, architecture.languages):
                confidence += 0.25
                reasons.append(f"languages matched: {', '.join(_ordered_intersection(capability.languages, architecture.languages))}")
            elif capability.languages:
                confidence -= 0.2

            if matched_frameworks:
                confidence += 0.25
                reasons.append(f"frameworks matched: {', '.join(matched_frameworks)}")
            elif capability.frameworks:
                confidence -= 0.1

            if matched_route_styles:
                confidence += 0.15
                reasons.append(f"route styles matched: {', '.join(matched_route_styles)}")
            elif capability.route_styles:
                confidence -= 0.05
        else:
            heuristic = script_path.stem.lower()
            if "discover" in heuristic:
                confidence += 0.25
                reasons.append("filename suggests discovery usage")
            if any(token in heuristic for token in ("interface", "route", "api")):
                confidence += 0.2
                reasons.append("filename mentions interface or route keywords")

        if script_path.parent == self.layout.generated_dir:
            confidence -= 0.05
        if script_path.parent == self.layout.scripts_dir:
            confidence += 0.05

        reason = "; ".join(reasons) if reasons else "heuristic fallback"
        return ScriptMatch(
            kind="discovery",
            path=str(script_path),
            confidence=max(0.0, min(1.0, round(confidence, 2))),
            reason=reason,
            source=source,
            input_mode=input_mode,
            matched_frameworks=matched_frameworks,
            matched_route_styles=matched_route_styles,
        )

    @staticmethod
    def _load_capability(script_path: Path) -> ScriptCapability | None:
        meta_path = script_path.with_suffix(".meta.json")
        if not meta_path.exists():
            return None
        try:
            payload = json.loads(meta_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return None
        if not isinstance(payload, dict):
            return None
        try:
            return ScriptCapability.from_dict(payload)
        except ValueError:
            return None


def _has_overlap(left: list[str], right: list[str]) -> bool:
    return bool(set(left).intersection(right))


def _ordered_intersection(left: list[str], right: list[str]) -> list[str]:
    right_set = set(right)
    return [item for item in left if item in right_set]
