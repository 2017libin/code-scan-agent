"""Discovery result validation through sampled source inspection."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from code_scan_agent.discovery.source_inspector import discover_interfaces_in_file, iter_python_files
from code_scan_agent.models import ArchitectureProfile, InterfaceRecord, ValidationReport


@dataclass(slots=True)
class DiscoveryValidator:
    """Validate discovered interfaces against a sampled subset of source files."""

    sample_size: int = 5
    min_precision: float = 0.8
    min_recall_hint: float = 0.8

    def validate(
        self,
        project_root: str | Path,
        architecture: ArchitectureProfile,
        interfaces: list[InterfaceRecord],
        scan_dir: str | Path | None = None,
    ) -> ValidationReport:
        del scan_dir
        resolved_root = Path(project_root).expanduser().resolve()
        sampled_files = self._select_sample_files(
            project_root=resolved_root,
            architecture=architecture,
            interfaces=interfaces,
        )

        checked_interfaces = 0
        matched = 0
        mismatched = 0
        missing = 0
        extra = 0
        expected_keys: set[tuple[str, str]] = set()
        discovered_by_key = {(item.method, item.path): item for item in interfaces}

        for relative_path in sampled_files:
            source_interfaces = discover_interfaces_in_file(resolved_root / relative_path, resolved_root)
            checked_interfaces += len(source_interfaces)

            source_by_key = {(item.method, item.path): item for item in source_interfaces}
            expected_keys.update(source_by_key)

            for key, expected in source_by_key.items():
                actual = discovered_by_key.get(key)
                if actual is None:
                    missing += 1
                    continue
                if actual.line != expected.line or actual.file_path != expected.file_path:
                    mismatched += 1
                    continue
                matched += 1

            if not relative_path.endswith("urls.py"):
                for interface in interfaces:
                    if interface.file_path != relative_path:
                        continue
                    key = (interface.method, interface.path)
                    if key not in source_by_key:
                        extra += 1

        if expected_keys:
            for key, actual in discovered_by_key.items():
                if key in expected_keys:
                    continue
                if actual.file_path in sampled_files and not actual.file_path.endswith("urls.py"):
                    extra += 1

        precision = _safe_ratio(matched, matched + mismatched + extra)
        recall_hint = _safe_ratio(matched, matched + mismatched + missing)
        if _has_django_like_framework(architecture):
            route_signal_count = _count_route_signals(resolved_root, architecture.api_entrypoints)
            if route_signal_count > len(interfaces):
                adjusted_denominator = matched + mismatched + missing + (route_signal_count - len(interfaces))
                recall_hint = _safe_ratio(matched, adjusted_denominator)

        needs_regeneration = _needs_regeneration(
            checked_interfaces=checked_interfaces,
            architecture=architecture,
            interfaces=interfaces,
            precision=precision,
            recall_hint=recall_hint,
            missing=missing,
            mismatched=mismatched,
            extra=extra,
            min_precision=self.min_precision,
            min_recall_hint=self.min_recall_hint,
        )

        return ValidationReport(
            sampled_files=sampled_files,
            checked_interfaces=checked_interfaces,
            matched=matched,
            mismatched=mismatched,
            missing=missing,
            extra=extra,
            precision=precision,
            recall_hint=recall_hint,
            needs_regeneration=needs_regeneration,
        )

    def _select_sample_files(
        self,
        project_root: Path,
        architecture: ArchitectureProfile,
        interfaces: list[InterfaceRecord],
    ) -> list[str]:
        candidates: list[str] = []
        django_like = _has_django_like_framework(architecture)
        if django_like:
            for path in architecture.api_entrypoints:
                if path.endswith("urls.py"):
                    _append_unique(candidates, path)
        for path in architecture.api_entrypoints:
            _append_unique(candidates, path)
        if not django_like:
            for interface in interfaces:
                _append_unique(candidates, interface.file_path)
        if len(candidates) < self.sample_size and django_like:
            for path in iter_python_files(project_root):
                relative_path = str(path.relative_to(project_root))
                if relative_path.endswith("urls.py"):
                    _append_unique(candidates, relative_path)
                if len(candidates) >= self.sample_size:
                    break
        if len(candidates) < self.sample_size and not django_like:
            for path in iter_python_files(project_root):
                _append_unique(candidates, str(path.relative_to(project_root)))
                if len(candidates) >= self.sample_size:
                    break
        return candidates[: self.sample_size]


def _append_unique(target: list[str], value: str) -> None:
    if value and value not in target:
        target.append(value)


def _safe_ratio(numerator: int, denominator: int) -> float | None:
    if denominator <= 0:
        return None
    return round(numerator / denominator, 4)


def _needs_regeneration(
    *,
    checked_interfaces: int,
    architecture: ArchitectureProfile,
    interfaces: list[InterfaceRecord],
    precision: float | None,
    recall_hint: float | None,
    missing: int,
    mismatched: int,
    extra: int,
    min_precision: float,
    min_recall_hint: float,
) -> bool:
    effective_min_recall = min_recall_hint
    if _has_django_like_framework(architecture):
        effective_min_recall = min(min_recall_hint, 0.3)
        if not interfaces:
            return True
        if all(_is_ignored_source(interface.file_path) for interface in interfaces):
            return True
        if architecture.api_entrypoints and all(_is_ignored_source(path) for path in architecture.api_entrypoints):
            return True
    if checked_interfaces == 0:
        return bool(architecture.api_entrypoints or architecture.frameworks or extra)
    if missing > 0 or mismatched > 0:
        return True
    if precision is not None and precision < min_precision:
        return True
    if recall_hint is not None and recall_hint < effective_min_recall:
        return True
    return False


def _has_django_like_framework(architecture: ArchitectureProfile) -> bool:
    frameworks = set(architecture.frameworks)
    return "django" in frameworks or "drf" in frameworks


def _is_ignored_source(path: str) -> bool:
    path_obj = Path(path)
    if path_obj.name == "conftest.py" or path_obj.name.startswith("test_"):
        return True
    return any(part in {"tests", "migrations"} for part in path_obj.parts)


def _count_route_signals(project_root: Path, candidate_files: list[str]) -> int:
    total = 0
    for relative_path in candidate_files:
        absolute_path = project_root / relative_path
        if not absolute_path.exists() or _is_ignored_source(relative_path):
            continue
        try:
            source = absolute_path.read_text(encoding="utf-8")
        except OSError:
            continue
        total += source.count("path(")
        total += source.count("re_path(")
        total += source.count(".register(")
    return total
