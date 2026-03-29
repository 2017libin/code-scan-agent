"""Static repository layout and strongly-typed runtime settings."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

import yaml


class SettingsError(ValueError):
    """Raised when the code-scan settings file is invalid."""


@dataclass(slots=True)
class LlmSettings:
    """LLM-related settings for scanner and verifier execution."""

    provider: str = "openai"
    model: str = "glm-5"
    verifier_model: str = "glm-5"
    api_key: str | None = None
    base_url: str | None = None
    temperature: float = 0.1

    def __post_init__(self) -> None:
        if not self.provider.strip():
            raise SettingsError("llm.provider must not be empty")
        if not self.model.strip():
            raise SettingsError("llm.model must not be empty")
        if not self.verifier_model.strip():
            raise SettingsError("llm.verifier_model must not be empty")
        self.api_key = _clean_optional(self.api_key)
        self.base_url = _clean_optional(self.base_url)
        if not 0.0 <= self.temperature <= 1.0:
            raise SettingsError("llm.temperature must be between 0.0 and 1.0")


@dataclass(slots=True)
class RuntimeSettings:
    """Runtime guards that apply to command execution and retries."""

    max_concurrency: int = 1
    command_timeout_seconds: int = 120
    llm_timeout_seconds: int = 180
    max_retries: int = 2
    online_preflight_enabled: bool = True
    budget_high_cost_threshold: int = 120

    def __post_init__(self) -> None:
        if self.max_concurrency < 1:
            raise SettingsError("runtime.max_concurrency must be >= 1")
        if self.command_timeout_seconds < 1:
            raise SettingsError("runtime.command_timeout_seconds must be >= 1")
        if self.llm_timeout_seconds < 1:
            raise SettingsError("runtime.llm_timeout_seconds must be >= 1")
        if self.max_retries < 0:
            raise SettingsError("runtime.max_retries must be >= 0")
        if self.budget_high_cost_threshold < 1:
            raise SettingsError("runtime.budget_high_cost_threshold must be >= 1")


@dataclass(slots=True)
class ScanSettings:
    """Defaults for individual scan requests."""

    default_categories: list[str] = field(default_factory=lambda: ["authorization"])

    def __post_init__(self) -> None:
        self.default_categories = _normalise_string_list(self.default_categories)
        if not self.default_categories:
            raise SettingsError("scan.default_categories must not be empty")


@dataclass(slots=True)
class Settings:
    """Root settings object consumed by the CLI and application container."""

    llm: LlmSettings = field(default_factory=LlmSettings)
    runtime: RuntimeSettings = field(default_factory=RuntimeSettings)
    scan: ScanSettings = field(default_factory=ScanSettings)

    @classmethod
    def from_dict(cls, raw: dict[str, Any] | None = None) -> "Settings":
        raw = raw or {}
        if not isinstance(raw, dict):
            raise SettingsError("settings payload must be a mapping")
        return cls(
            llm=LlmSettings(**_mapping(raw.get("llm"), "llm")),
            runtime=RuntimeSettings(**_mapping(raw.get("runtime"), "runtime")),
            scan=ScanSettings(**_mapping(raw.get("scan"), "scan")),
        )

    @classmethod
    def from_file(cls, path: str | Path) -> "Settings":
        settings_path = Path(path)
        try:
            payload = yaml.safe_load(settings_path.read_text(encoding="utf-8")) or {}
        except FileNotFoundError as exc:
            raise SettingsError(f"settings file does not exist: {settings_path}") from exc
        except yaml.YAMLError as exc:
            raise SettingsError(f"failed to parse YAML: {settings_path}") from exc
        return cls.from_dict(payload)

    def as_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True, slots=True)
class RepositoryLayout:
    """Fixed repository paths required by the v1 scaffold."""

    root_dir: Path
    configs_dir: Path
    prompts_dir: Path
    scanners_prompt_dir: Path
    scripts_dir: Path
    artifacts_dir: Path
    generated_dir: Path
    runs_dir: Path
    src_dir: Path

    @classmethod
    def from_root(cls, root_dir: str | Path | None = None) -> "RepositoryLayout":
        resolved_root = resolve_repo_root(root_dir)
        return cls(
            root_dir=resolved_root,
            configs_dir=resolved_root / "configs",
            prompts_dir=resolved_root / "prompts",
            scanners_prompt_dir=resolved_root / "prompts" / "scanners",
            scripts_dir=resolved_root / "scripts",
            artifacts_dir=resolved_root / "artifacts",
            generated_dir=resolved_root / "artifacts" / "generated",
            runs_dir=resolved_root / "artifacts" / "runs",
            src_dir=resolved_root / "src",
        )

    def ensure_directories(self) -> None:
        for path in (
            self.configs_dir,
            self.prompts_dir,
            self.scanners_prompt_dir,
            self.scripts_dir,
            self.artifacts_dir,
            self.generated_dir,
            self.runs_dir,
            self.src_dir,
        ):
            path.mkdir(parents=True, exist_ok=True)


def resolve_repo_root(root_dir: str | Path | None = None) -> Path:
    """Resolve the repository root for the current checkout."""

    if root_dir is not None:
        return Path(root_dir).expanduser().resolve()
    for candidate in (Path.cwd().resolve(), *Path.cwd().resolve().parents):
        if (candidate / "configs" / "settings.yaml").exists():
            return candidate
        if (candidate / "configs" / "settings.example.yaml").exists():
            return candidate
    return Path(__file__).resolve().parents[2]


def resolve_settings_path(
    settings_path: str | Path | None = None,
    root_dir: str | Path | None = None,
) -> Path:
    """Resolve the active settings file.

    The scaffold prefers a local ``configs/settings.yaml`` override and falls back to
    the checked-in example file when no override exists.
    """

    if settings_path is not None:
        return Path(settings_path).expanduser().resolve()

    layout = RepositoryLayout.from_root(root_dir)
    preferred = layout.configs_dir / "settings.yaml"
    if preferred.exists():
        return preferred
    return layout.configs_dir / "settings.example.yaml"


def load_settings(
    settings_path: str | Path | None = None,
    root_dir: str | Path | None = None,
) -> tuple[Settings, Path]:
    """Load settings and return both the parsed object and its source path."""

    resolved_path = resolve_settings_path(settings_path=settings_path, root_dir=root_dir)
    return Settings.from_file(resolved_path), resolved_path


def _mapping(value: Any, section_name: str) -> dict[str, Any]:
    if value is None:
        return {}
    if not isinstance(value, dict):
        raise SettingsError(f"{section_name} must be a mapping")
    return value


def _clean_optional(value: str | None) -> str | None:
    if value is None:
        return None
    cleaned = str(value).strip()
    return cleaned or None


def _normalise_string_list(values: list[str] | tuple[str, ...] | str) -> list[str]:
    if isinstance(values, str):
        candidates = [values]
    else:
        candidates = list(values)

    result: list[str] = []
    seen: set[str] = set()
    for candidate in candidates:
        for item in str(candidate).split(","):
            cleaned = item.strip()
            if cleaned and cleaned not in seen:
                seen.add(cleaned)
                result.append(cleaned)
    return result
