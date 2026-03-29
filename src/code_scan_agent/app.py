"""Application container for wiring settings and scaffold dependencies."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from .agents import (
    OpenAIDecisionProvider,
    ProviderError,
    ScannerExecutor,
    VerifierExecutor,
    build_decision_provider,
)
from .aggregation import FindingAggregator
from .architecture import ArchitectureAnalyzer
from .checkers import AuthChecker, CallGraphChecker, CheckerRunner
from .config import RepositoryLayout, Settings, SettingsError, load_settings
from .discovery import (
    DiscoveryLlmClient,
    DiscoveryLlmValidator,
    DiscoveryRunner,
    DiscoveryScriptGenerator,
    DiscoveryScriptRepairer,
    DiscoveryScriptResolver,
    DiscoveryValidator,
)
from .planning import TaskBuilder
from .storage import ArtifactStore
from .orchestrator import CommandResult, LeadOrchestrator, TaskManager
from .registry import ScannerRegistryLoader


@dataclass(slots=True)
class App:
    """Create and expose the minimal runtime container for the CLI."""

    settings: Settings
    layout: RepositoryLayout
    settings_path: Path
    artifact_store: ArtifactStore
    registry_loader: ScannerRegistryLoader
    architecture_analyzer: ArchitectureAnalyzer
    discovery_script_resolver: DiscoveryScriptResolver
    discovery_runner: DiscoveryRunner
    discovery_validator: DiscoveryValidator
    discovery_script_generator: DiscoveryScriptGenerator
    discovery_script_repairer: DiscoveryScriptRepairer
    discovery_llm_validator: DiscoveryLlmValidator
    task_builder: TaskBuilder
    checker_runner: CheckerRunner
    task_manager: TaskManager
    scanner_executor: ScannerExecutor
    finding_aggregator: FindingAggregator
    verifier_executor: VerifierExecutor
    orchestrator: LeadOrchestrator

    @classmethod
    def from_settings_path(
        cls,
        settings_path: str | Path | None = None,
        root_dir: str | Path | None = None,
    ) -> "App":
        resolved_root_dir = root_dir
        if resolved_root_dir is None and settings_path is not None:
            resolved_root_dir = Path(settings_path).expanduser().resolve().parents[1]

        settings, resolved_settings_path = load_settings(
            settings_path=settings_path,
            root_dir=resolved_root_dir,
        )
        layout = RepositoryLayout.from_root(resolved_root_dir)
        layout.ensure_directories()

        artifact_store = ArtifactStore(runs_dir=layout.runs_dir)
        registry_loader = ScannerRegistryLoader(prompt_dir=layout.scanners_prompt_dir)
        architecture_analyzer = ArchitectureAnalyzer()
        discovery_script_resolver = DiscoveryScriptResolver(layout=layout)
        discovery_runner = DiscoveryRunner(
            layout=layout,
            command_timeout_seconds=settings.runtime.command_timeout_seconds,
        )
        discovery_validator = DiscoveryValidator()
        task_builder = TaskBuilder()
        checker_runner = CheckerRunner(
            checkers=[
                CallGraphChecker(),
                AuthChecker(),
            ]
        )
        task_manager = TaskManager(artifact_store=artifact_store)
        try:
            decision_provider = build_decision_provider(settings.llm)
        except ProviderError as exc:
            raise SettingsError(str(exc)) from exc
        _apply_runtime_client_options(decision_provider, settings)
        if not isinstance(decision_provider, OpenAIDecisionProvider):
            raise SettingsError("discovery llm enhancement requires OpenAIDecisionProvider")
        discovery_llm_client = DiscoveryLlmClient(
            client=decision_provider.client,
            model=settings.llm.model,
            temperature=settings.llm.temperature,
        )
        discovery_script_generator = DiscoveryScriptGenerator(
            layout=layout,
            llm_client=discovery_llm_client,
        )
        discovery_script_repairer = DiscoveryScriptRepairer(
            layout=layout,
            llm_client=discovery_llm_client,
        )
        discovery_llm_validator = DiscoveryLlmValidator(llm_client=discovery_llm_client)
        scanner_executor = ScannerExecutor(
            provider=decision_provider,
            artifact_store=artifact_store,
        )
        finding_aggregator = FindingAggregator()
        verifier_executor = VerifierExecutor(
            provider=decision_provider,
            artifact_store=artifact_store,
        )
        orchestrator = LeadOrchestrator(
            settings=settings,
            layout=layout,
            artifact_store=artifact_store,
            registry_loader=registry_loader,
            architecture_analyzer=architecture_analyzer,
            discovery_script_resolver=discovery_script_resolver,
            discovery_runner=discovery_runner,
            discovery_validator=discovery_validator,
            discovery_script_generator=discovery_script_generator,
            discovery_script_repairer=discovery_script_repairer,
            discovery_llm_validator=discovery_llm_validator,
            task_builder=task_builder,
            checker_runner=checker_runner,
            task_manager=task_manager,
            scanner_executor=scanner_executor,
            finding_aggregator=finding_aggregator,
            verifier_executor=verifier_executor,
            decision_provider=decision_provider,
        )

        return cls(
            settings=settings,
            layout=layout,
            settings_path=resolved_settings_path,
            artifact_store=artifact_store,
            registry_loader=registry_loader,
            architecture_analyzer=architecture_analyzer,
            discovery_script_resolver=discovery_script_resolver,
            discovery_runner=discovery_runner,
            discovery_validator=discovery_validator,
            discovery_script_generator=discovery_script_generator,
            discovery_script_repairer=discovery_script_repairer,
            discovery_llm_validator=discovery_llm_validator,
            task_builder=task_builder,
            checker_runner=checker_runner,
            task_manager=task_manager,
            scanner_executor=scanner_executor,
            finding_aggregator=finding_aggregator,
            verifier_executor=verifier_executor,
            orchestrator=orchestrator,
        )

    def scan(
        self,
        project_root: str | Path,
        categories: list[str],
        scan_id: str | None = None,
        task_limit: int | None = None,
    ) -> CommandResult:
        return self.orchestrator.run_scan(
            project_root=project_root,
            categories=categories,
            scan_id=scan_id,
            task_limit=task_limit,
        )

    def resume(self, scan_id: str) -> CommandResult:
        return self.orchestrator.resume_scan(scan_id=scan_id)

    def verify(self, scan_id: str) -> CommandResult:
        return self.orchestrator.rerun_verification(scan_id=scan_id)


def _apply_runtime_client_options(provider: object, settings: Settings) -> None:
    client = getattr(provider, "client", None)
    with_options = getattr(client, "with_options", None)
    if not callable(with_options):
        return
    try:
        configured_client = with_options(
            timeout=float(settings.runtime.llm_timeout_seconds),
            max_retries=settings.runtime.max_retries,
        )
    except TypeError:
        return
    if configured_client is not None:
        setattr(provider, "client", configured_client)
