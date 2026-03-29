"""Lead orchestrator for the artifact-first code-scan v1 pipeline."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import UTC, datetime
import hashlib
from pathlib import Path
import random
import shutil
from typing import Any, Sequence

from code_scan_agent.aggregation import build_raw_finding_map
from code_scan_agent.config import RepositoryLayout, Settings
from code_scan_agent.discovery.source_inspector import iter_python_files
from code_scan_agent.models import (
    AgentRunRecord,
    ArchitectureProfile,
    CandidateFinding,
    DiscoveryAttemptRecord,
    InterfaceRecord,
    LlmValidationReport,
    ProviderPreflightReport,
    RawFinding,
    ScanEvent,
    ScanRequest,
    ScanRunState,
    ScanSummary,
    ScanTask,
    ScannerDefinition,
    ScriptMatch,
    TaskFacts,
    ValidationReport,
    VerifiedFinding,
)
from code_scan_agent.storage import ArtifactStore

from code_scan_agent.agents.observability import AgentRunLogger
from code_scan_agent.agents.providers import ProviderError, classify_provider_error


@dataclass(slots=True)
class CommandResult:
    """Structured response returned by top-level CLI commands."""

    action: str
    status: str
    message: str
    scan_id: str | None = None
    output_dir: str | None = None
    payload: dict[str, Any] = field(default_factory=dict)

    def as_dict(self) -> dict[str, Any]:
        data: dict[str, Any] = {
            "action": self.action,
            "status": self.status,
            "message": self.message,
        }
        if self.scan_id is not None:
            data["scan_id"] = self.scan_id
        if self.output_dir is not None:
            data["output_dir"] = self.output_dir
        if self.payload:
            data["payload"] = self.payload
        return data


@dataclass(slots=True)
class _DiscoveryExecutionResult:
    script_match: ScriptMatch
    interfaces: list[InterfaceRecord]
    validation: ValidationReport


class LeadOrchestrator:
    """Application orchestrator for the end-to-end scan pipeline."""

    def __init__(
        self,
        settings: Settings,
        layout: RepositoryLayout,
        artifact_store: ArtifactStore,
        registry_loader: Any,
        architecture_analyzer: Any,
        discovery_script_resolver: Any,
        discovery_runner: Any,
        discovery_validator: Any,
        discovery_script_generator: Any,
        discovery_script_repairer: Any,
        discovery_llm_validator: Any,
        task_builder: Any,
        checker_runner: Any,
        task_manager: Any,
        scanner_executor: Any,
        finding_aggregator: Any,
        verifier_executor: Any,
        decision_provider: Any,
    ) -> None:
        self.settings = settings
        self.layout = layout
        self.artifact_store = artifact_store
        self.registry_loader = registry_loader
        self.architecture_analyzer = architecture_analyzer
        self.discovery_script_resolver = discovery_script_resolver
        self.discovery_runner = discovery_runner
        self.discovery_validator = discovery_validator
        self.discovery_script_generator = discovery_script_generator
        self.discovery_script_repairer = discovery_script_repairer
        self.discovery_llm_validator = discovery_llm_validator
        self.task_builder = task_builder
        self.checker_runner = checker_runner
        self.task_manager = task_manager
        self.scanner_executor = scanner_executor
        self.finding_aggregator = finding_aggregator
        self.verifier_executor = verifier_executor
        self.decision_provider = decision_provider

    def run_scan(
        self,
        project_root: str | Path,
        categories: Sequence[str],
        scan_id: str | None = None,
        task_limit: int | None = None,
    ) -> CommandResult:
        resolved_scan_id = scan_id or self._generate_scan_id()
        output_dir = self.artifact_store.create_run_dir(resolved_scan_id)
        resolved_project_root = Path(project_root).expanduser().resolve()
        registry = self._load_registry()
        requested_categories = self._normalise_categories(categories)
        self._ensure_requested_categories(requested_categories, registry)

        request = ScanRequest(
            scan_id=resolved_scan_id,
            project_root=str(resolved_project_root),
            requested_categories=list(requested_categories),
            output_dir=str(output_dir),
        )
        started_at = self._timestamp()
        summary = ScanSummary(
            scan_id=resolved_scan_id,
            project_root=request.project_root,
            requested_categories=request.requested_categories,
            started_at=started_at,
            status="created",
        )
        run_state = ScanRunState(
            scan_id=resolved_scan_id,
            status="created",
            current_phase="created",
            started_at=started_at,
            updated_at=started_at,
        )

        self._reset_run_artifacts(output_dir)
        self.artifact_store.write_json(output_dir / "scanner_registry.json", list(registry.values()))

        created_event, event_counter = self._make_event(
            1,
            scan_id=resolved_scan_id,
            phase="created",
            event_type="phase_started",
            status="created",
            payload={
                "project_root": request.project_root,
                "requested_categories": request.requested_categories,
            },
        )
        self.artifact_store.append_jsonl(output_dir / "events.jsonl", created_event)
        run_state.last_event_id = created_event.event_id
        run_state.last_successful_checkpoint = "scanner_registry.json"
        self.artifact_store.write_json(output_dir / "run_state.json", run_state)
        self.artifact_store.write_json(output_dir / "summary.json", summary)

        try:
            discovery_started, event_counter = self._make_event(
                event_counter,
                scan_id=resolved_scan_id,
                phase="discovering",
                event_type="phase_started",
                status="discovering",
                payload={"project_root": request.project_root},
            )
            self.artifact_store.append_jsonl(output_dir / "events.jsonl", discovery_started)
            run_state.current_phase = "discovering"
            run_state.status = "discovering"
            run_state.updated_at = discovery_started.created_at
            run_state.last_event_id = discovery_started.event_id
            run_state.completed_phases = self._complete_phase(run_state.completed_phases, "created")
            self.artifact_store.write_json(output_dir / "run_state.json", run_state)

            architecture = self._analyze_architecture(request.project_root)
            self.artifact_store.write_json(output_dir / "architecture_profile.json", architecture)
            run_state.last_successful_checkpoint = "architecture_profile.json"
            run_state.updated_at = self._timestamp()
            self.artifact_store.write_json(output_dir / "run_state.json", run_state)

            discovery_result = self._execute_discovery_with_llm(
                scan_id=resolved_scan_id,
                project_root=request.project_root,
                scan_dir=output_dir,
                architecture=architecture,
            )
            script_match = discovery_result.script_match
            self.artifact_store.write_json(output_dir / "script_match.json", script_match)
            run_state.last_successful_checkpoint = "script_match.json"
            run_state.updated_at = self._timestamp()
            self.artifact_store.write_json(output_dir / "run_state.json", run_state)

            interfaces = discovery_result.interfaces
            self.artifact_store.write_json(output_dir / "interfaces.json", interfaces)
            run_state.last_successful_checkpoint = "interfaces.json"
            run_state.updated_at = self._timestamp()
            self.artifact_store.write_json(output_dir / "run_state.json", run_state)

            validation = discovery_result.validation
            self.artifact_store.write_json(output_dir / "validation_report.json", validation)
            run_state.last_successful_checkpoint = "validation_report.json"
            run_state.updated_at = self._timestamp()
            self.artifact_store.write_json(output_dir / "run_state.json", run_state)

            if validation.needs_regeneration:
                raise RuntimeError("discovery validation requires regeneration before planning can start")

            discovering_completed, event_counter = self._make_event(
                event_counter,
                scan_id=resolved_scan_id,
                phase="discovering",
                event_type="phase_completed",
                status="planning",
                payload={"last_checkpoint": "validation_report.json"},
            )
            self.artifact_store.append_jsonl(output_dir / "events.jsonl", discovering_completed)

            run_state.status = "planning"
            run_state.current_phase = "planning"
            run_state.completed_phases = self._complete_phase(run_state.completed_phases, "discovering")
            run_state.last_event_id = discovering_completed.event_id
            run_state.updated_at = discovering_completed.created_at
            self.artifact_store.write_json(output_dir / "run_state.json", run_state)

            summary.interface_count = len(interfaces)
            summary.status = "planning"
            self.artifact_store.write_json(output_dir / "summary.json", summary)

            planned_tasks = self._build_tasks(
                scan_id=resolved_scan_id,
                interfaces=interfaces,
                requested_categories=request.requested_categories,
            )
            self._apply_task_budget(summary, planned_tasks, task_limit=task_limit)
            tasks = self._select_tasks_for_run(planned_tasks, task_limit=task_limit)
            if len(tasks) != len(planned_tasks):
                canary_event, event_counter = self._make_event(
                    event_counter,
                    scan_id=resolved_scan_id,
                    phase="planning",
                    event_type="task_selection_applied",
                    status="planning",
                    payload={
                        "selection_mode": "first_n",
                        "planned_task_count": len(planned_tasks),
                        "selected_task_count": len(tasks),
                        "task_limit": task_limit,
                    },
                )
                self.artifact_store.append_jsonl(output_dir / "events.jsonl", canary_event)
            budget_event, event_counter = self._make_event(
                event_counter,
                scan_id=resolved_scan_id,
                phase="planning",
                event_type="budget_estimated",
                status="planning",
                payload={
                    "planned_task_count": summary.planned_task_count,
                    "selected_task_count": len(tasks),
                    "estimated_preflight_call_count": summary.estimated_preflight_call_count,
                    "estimated_scanner_call_count": summary.estimated_scanner_call_count,
                    "estimated_verifier_call_count": summary.estimated_verifier_call_count,
                    "estimated_llm_call_count": summary.estimated_llm_call_count,
                    "high_cost_run": summary.high_cost_run,
                    "cost_warning": summary.cost_warning,
                },
            )
            self.artifact_store.append_jsonl(output_dir / "events.jsonl", budget_event)
            self.task_manager.initialize(
                scan_dir=output_dir,
                scan_id=resolved_scan_id,
                tasks=tasks,
                next_event_counter=event_counter,
            )
            run_state.last_successful_checkpoint = "tasks.json"
            run_state.updated_at = self._timestamp()
            self.artifact_store.write_json(output_dir / "run_state.json", run_state)

            summary.task_count = len(tasks)
            summary.status = "planning"
            self._refresh_summary_from_tasks(summary, self.task_manager.snapshot())
            self.artifact_store.write_json(output_dir / "summary.json", summary)

            planning_completed, event_counter = self._make_event(
                self.task_manager.next_event_counter,
                scan_id=resolved_scan_id,
                phase="planning",
                event_type="phase_completed",
                status="preflight",
                payload={"last_checkpoint": "tasks.json"},
            )
            self.artifact_store.append_jsonl(output_dir / "events.jsonl", planning_completed)

            run_state.status = "preflight"
            run_state.current_phase = "preflight"
            run_state.completed_phases = self._complete_phase(run_state.completed_phases, "planning")
            run_state.last_event_id = planning_completed.event_id
            run_state.updated_at = planning_completed.created_at
            self.artifact_store.write_json(output_dir / "run_state.json", run_state)

            event_counter = self._run_provider_preflight(
                scan_id=resolved_scan_id,
                scan_dir=output_dir,
                run_state=run_state,
                summary=summary,
                event_counter=event_counter,
                purpose="scan",
                models=_unique_models(
                    [
                        self.settings.llm.model,
                        self.settings.llm.verifier_model,
                    ]
                ),
            )

            scanning_started, event_counter = self._make_event(
                event_counter,
                scan_id=resolved_scan_id,
                phase="scanning",
                event_type="phase_started",
                status="scanning",
                payload={"task_count": len(tasks)},
            )
            self.artifact_store.append_jsonl(output_dir / "events.jsonl", scanning_started)

            run_state.status = "scanning"
            run_state.current_phase = "scanning"
            run_state.completed_phases = self._complete_phase(run_state.completed_phases, "preflight")
            run_state.last_event_id = scanning_started.event_id
            run_state.updated_at = scanning_started.created_at
            self.artifact_store.write_json(output_dir / "run_state.json", run_state)

            raw_findings, event_counter = self._run_scanner_stage(
                scan_dir=output_dir,
                request=request,
                registry=registry,
                event_counter=event_counter,
            )
            run_state.last_successful_checkpoint = "findings.raw.jsonl"
            run_state.last_event_id = self.task_manager.last_event_id or scanning_started.event_id
            run_state.updated_at = self._timestamp()
            self.artifact_store.write_json(output_dir / "run_state.json", run_state)

            summary.status = "scanning"
            summary.raw_finding_count = self._count_flat_findings(raw_findings)
            self._refresh_summary_from_tasks(summary, self.task_manager.snapshot())
            self.artifact_store.write_json(output_dir / "summary.json", summary)

            candidates, verified, event_counter = self._aggregate_and_verify(
                scan_dir=output_dir,
                request=request,
                run_state=run_state,
                summary=summary,
                event_counter=event_counter,
            )

        except Exception as exc:
            event_counter = max(event_counter, getattr(self.task_manager, "next_event_counter", event_counter))
            error_category, retryable = self._classify_failure(exc, phase=run_state.current_phase)
            failed_event, _ = self._make_event(
                event_counter,
                scan_id=resolved_scan_id,
                phase="failed",
                event_type="phase_failed",
                status="failed",
                payload={
                    "error": str(exc),
                    "error_category": error_category,
                    "retryable": retryable,
                },
            )
            self.artifact_store.append_jsonl(output_dir / "events.jsonl", failed_event)
            run_state.status = "failed"
            run_state.current_phase = "failed"
            run_state.last_error = str(exc)
            run_state.last_error_category = error_category
            run_state.last_error_retryable = retryable
            run_state.last_event_id = failed_event.event_id
            run_state.updated_at = failed_event.created_at
            run_state.finished_at = failed_event.created_at
            summary.status = "failed"
            summary.last_error_category = error_category
            summary.last_error_retryable = retryable
            summary.finished_at = failed_event.created_at
            self._refresh_summary_from_tasks(summary, self._safe_task_snapshot())
            self.artifact_store.write_json(output_dir / "run_state.json", run_state)
            self.artifact_store.write_json(output_dir / "summary.json", summary)
            return CommandResult(
                action="scan",
                status="failed",
                scan_id=resolved_scan_id,
                output_dir=str(output_dir),
                message=f"扫描流程失败：{exc}",
                payload={
                    "project_root": request.project_root,
                    "requested_categories": request.requested_categories,
                    "default_provider": self.settings.llm.provider,
                },
            )

        return CommandResult(
            action="scan",
            status="completed",
            scan_id=resolved_scan_id,
            output_dir=str(output_dir),
            message="扫描流程已完成，已生成 raw/candidate/final finding artifact 闭环。",
            payload=self._build_result_payload(
                request=request,
                registry=registry,
                summary=summary,
                candidates=candidates,
                verified=verified,
            ),
        )

    def resume_scan(self, scan_id: str) -> CommandResult:
        output_dir = self.layout.runs_dir / scan_id
        if not output_dir.exists():
            return CommandResult(
                action="resume",
                status="missing",
                scan_id=scan_id,
                output_dir=str(output_dir),
                message="运行目录不存在，请先执行 scan 创建该 scan_id。",
            )

        summary = self._load_summary(output_dir)
        run_state = self._load_run_state(output_dir)
        if summary is None or run_state is None:
            return CommandResult(
                action="resume",
                status="scaffolded",
                scan_id=scan_id,
                output_dir=str(output_dir),
                message="已定位运行目录，但缺少 summary.json 或 run_state.json，暂无法恢复。",
            )
        if not (output_dir / "tasks.json").exists():
            return CommandResult(
                action="resume",
                status="scaffolded",
                scan_id=scan_id,
                output_dir=str(output_dir),
                message="当前 resume 仅支持从 tasks.json 之后的阶段恢复。",
                payload={"run_state": run_state.as_dict()},
            )

        request = ScanRequest(
            scan_id=scan_id,
            project_root=summary.project_root,
            requested_categories=summary.requested_categories,
            output_dir=str(output_dir),
        )
        registry = self._load_registry()
        self._ensure_requested_categories(request.requested_categories, registry)

        if run_state.status == "completed" and (output_dir / "findings.final.jsonl").exists():
            verified = self._read_verified_findings(output_dir)
            candidates = self._read_candidates(output_dir)
            return CommandResult(
                action="resume",
                status="completed",
                scan_id=scan_id,
                output_dir=str(output_dir),
                message="该运行已经完成，没有剩余阶段需要恢复。",
                payload=self._build_result_payload(
                    request=request,
                    registry=registry,
                    summary=summary,
                    candidates=candidates,
                    verified=verified,
                ),
            )

        event_counter = self._next_event_counter(output_dir)
        self.task_manager.load(output_dir, scan_id=scan_id, next_event_counter=event_counter)

        try:
            preflight_started, event_counter = self._make_event(
                event_counter,
                scan_id=scan_id,
                phase="preflight",
                event_type="phase_started",
                status="preflight",
                payload={"resume": True},
            )
            self.artifact_store.append_jsonl(output_dir / "events.jsonl", preflight_started)
            run_state.status = "preflight"
            run_state.current_phase = "preflight"
            run_state.last_event_id = preflight_started.event_id
            run_state.updated_at = preflight_started.created_at
            self.artifact_store.write_json(output_dir / "run_state.json", run_state)

            event_counter = self._run_provider_preflight(
                scan_id=scan_id,
                scan_dir=output_dir,
                run_state=run_state,
                summary=summary,
                event_counter=event_counter,
                purpose="resume_scan",
                models=_unique_models(
                    [
                        self.settings.llm.model,
                        self.settings.llm.verifier_model,
                    ]
                ),
                resume=True,
            )

            scanning_started, event_counter = self._make_event(
                event_counter,
                scan_id=scan_id,
                phase="scanning",
                event_type="phase_started",
                status="scanning",
                payload={"resume": True},
            )
            self.artifact_store.append_jsonl(output_dir / "events.jsonl", scanning_started)
            run_state.status = "scanning"
            run_state.current_phase = "scanning"
            run_state.completed_phases = self._complete_phase(run_state.completed_phases, "preflight")
            run_state.last_event_id = scanning_started.event_id
            run_state.updated_at = scanning_started.created_at
            self.artifact_store.write_json(output_dir / "run_state.json", run_state)

            raw_findings, event_counter = self._run_scanner_stage(
                scan_dir=output_dir,
                request=request,
                registry=registry,
                event_counter=event_counter,
            )
            run_state.last_successful_checkpoint = "findings.raw.jsonl"
            run_state.last_event_id = self.task_manager.last_event_id or scanning_started.event_id
            run_state.updated_at = self._timestamp()
            self.artifact_store.write_json(output_dir / "run_state.json", run_state)

            summary.status = "scanning"
            summary.raw_finding_count = self._count_flat_findings(raw_findings)
            self._refresh_summary_from_tasks(summary, self.task_manager.snapshot())
            self.artifact_store.write_json(output_dir / "summary.json", summary)

            candidates, verified, event_counter = self._aggregate_and_verify(
                scan_dir=output_dir,
                request=request,
                run_state=run_state,
                summary=summary,
                event_counter=event_counter,
            )
        except Exception as exc:
            error_category, retryable = self._classify_failure(exc, phase=run_state.current_phase)
            failed_event, _ = self._make_event(
                max(event_counter, getattr(self.task_manager, "next_event_counter", event_counter)),
                scan_id=scan_id,
                phase="failed",
                event_type="phase_failed",
                status="failed",
                payload={
                    "error": str(exc),
                    "error_category": error_category,
                    "retryable": retryable,
                    "resume": True,
                },
            )
            self.artifact_store.append_jsonl(output_dir / "events.jsonl", failed_event)
            run_state.status = "failed"
            run_state.current_phase = "failed"
            run_state.last_error = str(exc)
            run_state.last_error_category = error_category
            run_state.last_error_retryable = retryable
            run_state.last_event_id = failed_event.event_id
            run_state.updated_at = failed_event.created_at
            run_state.finished_at = failed_event.created_at
            self.artifact_store.write_json(output_dir / "run_state.json", run_state)
            summary.status = "failed"
            summary.last_error_category = error_category
            summary.last_error_retryable = retryable
            summary.finished_at = failed_event.created_at
            self._refresh_summary_from_tasks(summary, self._safe_task_snapshot())
            self.artifact_store.write_json(output_dir / "summary.json", summary)
            return CommandResult(
                action="resume",
                status="failed",
                scan_id=scan_id,
                output_dir=str(output_dir),
                message=f"恢复运行失败：{exc}",
                payload={"run_state": run_state.as_dict()},
            )

        return CommandResult(
            action="resume",
            status="completed",
            scan_id=scan_id,
            output_dir=str(output_dir),
            message="已根据现有 checkpoints 补齐剩余阶段并完成扫描。",
            payload=self._build_result_payload(
                request=request,
                registry=registry,
                summary=summary,
                candidates=candidates,
                verified=verified,
            ),
        )

    def rerun_verification(self, scan_id: str) -> CommandResult:
        output_dir = self.layout.runs_dir / scan_id
        if not output_dir.exists():
            return CommandResult(
                action="verify",
                status="missing",
                scan_id=scan_id,
                output_dir=str(output_dir),
                message="运行目录不存在，请先执行 scan 创建该 scan_id。",
            )

        summary = self._load_summary(output_dir)
        run_state = self._load_run_state(output_dir)
        if summary is None or run_state is None:
            return CommandResult(
                action="verify",
                status="scaffolded",
                scan_id=scan_id,
                output_dir=str(output_dir),
                message="已定位运行目录，但缺少 summary.json 或 run_state.json，暂无法重跑验证。",
            )

        request = ScanRequest(
            scan_id=scan_id,
            project_root=summary.project_root,
            requested_categories=summary.requested_categories,
            output_dir=str(output_dir),
        )
        registry = self._load_registry()
        self._ensure_requested_categories(request.requested_categories, registry)
        event_counter = self._next_event_counter(output_dir)

        if (output_dir / "tasks.json").exists():
            self.task_manager.load(output_dir, scan_id=scan_id, next_event_counter=event_counter)

        raw_findings = self._read_raw_findings(output_dir)
        candidates = self._read_candidates(output_dir)
        if not candidates:
            candidates = self.finding_aggregator.aggregate(scan_id, raw_findings)
            self.artifact_store.write_json(output_dir / "findings.candidates.json", candidates)

        try:
            if candidates:
                preflight_started, event_counter = self._make_event(
                    event_counter,
                    scan_id=scan_id,
                    phase="preflight",
                    event_type="phase_started",
                    status="preflight",
                    payload={"rerun": True, "candidate_count": len(candidates)},
                )
                self.artifact_store.append_jsonl(output_dir / "events.jsonl", preflight_started)
                run_state.status = "preflight"
                run_state.current_phase = "preflight"
                run_state.last_event_id = preflight_started.event_id
                run_state.updated_at = preflight_started.created_at
                self.artifact_store.write_json(output_dir / "run_state.json", run_state)

                event_counter = self._run_provider_preflight(
                    scan_id=scan_id,
                    scan_dir=output_dir,
                    run_state=run_state,
                    summary=summary,
                    event_counter=event_counter,
                    purpose="verify",
                    models=_unique_models([self.settings.llm.verifier_model]),
                    rerun=True,
                )

            verifying_started, event_counter = self._make_event(
                event_counter,
                scan_id=scan_id,
                phase="verifying",
                event_type="phase_started",
                status="verifying",
                payload={"rerun": True, "candidate_count": len(candidates)},
            )
            self.artifact_store.append_jsonl(output_dir / "events.jsonl", verifying_started)
            run_state.status = "verifying"
            run_state.current_phase = "verifying"
            if candidates:
                run_state.completed_phases = self._complete_phase(run_state.completed_phases, "preflight")
            run_state.last_event_id = verifying_started.event_id
            run_state.updated_at = verifying_started.created_at
            self.artifact_store.write_json(output_dir / "run_state.json", run_state)

            verified = self.verifier_executor.run(
                candidates,
                raw_finding_map=build_raw_finding_map(raw_findings),
                scan_dir=output_dir,
                task_id_by_interface=self._build_task_id_by_interface(),
            )
            self.artifact_store.write_jsonl(output_dir / "findings.final.jsonl", verified)

            if (output_dir / "tasks.json").exists():
                self.task_manager.next_event_counter = event_counter
                self._apply_verifier_task_statuses(candidates, verified)

            completed_event, _ = self._make_event(
                max(event_counter, getattr(self.task_manager, "next_event_counter", event_counter)),
                scan_id=scan_id,
                phase="completed",
                event_type="phase_completed",
                status="completed",
                payload={"rerun": True, "verified_finding_count": len(verified)},
            )
            self.artifact_store.append_jsonl(output_dir / "events.jsonl", completed_event)
            run_state.status = "completed"
            run_state.current_phase = "completed"
            run_state.completed_phases = self._complete_phase(run_state.completed_phases, "verifying")
            run_state.last_successful_checkpoint = "findings.final.jsonl"
            run_state.last_event_id = completed_event.event_id
            run_state.updated_at = completed_event.created_at
            run_state.finished_at = completed_event.created_at
            run_state.last_error = None
            run_state.last_error_category = None
            run_state.last_error_retryable = None
            self.artifact_store.write_json(output_dir / "run_state.json", run_state)

            summary.status = "completed"
            summary.candidate_finding_count = len(candidates)
            summary.verified_finding_count = len(verified)
            summary.final_confirmed_count = len([item for item in verified if item.verdict == "confirmed"])
            summary.last_error_category = None
            summary.last_error_retryable = None
            self._refresh_summary_from_tasks(summary, self._safe_task_snapshot())
            self.artifact_store.write_json(output_dir / "summary.json", summary)
        except Exception as exc:
            error_category, retryable = self._classify_failure(exc, phase=run_state.current_phase)
            failed_event, _ = self._make_event(
                max(event_counter, getattr(self.task_manager, "next_event_counter", event_counter)),
                scan_id=scan_id,
                phase="failed",
                event_type="phase_failed",
                status="failed",
                payload={
                    "error": str(exc),
                    "error_category": error_category,
                    "retryable": retryable,
                    "rerun": True,
                },
            )
            self.artifact_store.append_jsonl(output_dir / "events.jsonl", failed_event)
            run_state.status = "failed"
            run_state.current_phase = "failed"
            run_state.last_error = str(exc)
            run_state.last_error_category = error_category
            run_state.last_error_retryable = retryable
            run_state.last_event_id = failed_event.event_id
            run_state.updated_at = failed_event.created_at
            run_state.finished_at = failed_event.created_at
            self.artifact_store.write_json(output_dir / "run_state.json", run_state)
            summary.status = "failed"
            summary.last_error_category = error_category
            summary.last_error_retryable = retryable
            summary.finished_at = failed_event.created_at
            self.artifact_store.write_json(output_dir / "summary.json", summary)
            return CommandResult(
                action="verify",
                status="failed",
                scan_id=scan_id,
                output_dir=str(output_dir),
                message=f"重跑验证失败：{exc}",
            )

        return CommandResult(
            action="verify",
            status="completed",
            scan_id=scan_id,
            output_dir=str(output_dir),
            message="已基于现有候选结果重写 findings.final.jsonl。",
            payload=self._build_result_payload(
                request=request,
                registry=registry,
                summary=summary,
                candidates=candidates,
                verified=verified,
            ),
        )

    def _aggregate_and_verify(
        self,
        *,
        scan_dir: Path,
        request: ScanRequest,
        run_state: ScanRunState,
        summary: ScanSummary,
        event_counter: int,
    ) -> tuple[list[CandidateFinding], list[VerifiedFinding], int]:
        scan_id = request.scan_id
        scanning_completed, event_counter = self._make_event(
            max(event_counter, getattr(self.task_manager, "next_event_counter", event_counter)),
            scan_id=scan_id,
            phase="scanning",
            event_type="phase_completed",
            status="aggregating",
            payload={"last_checkpoint": "findings.raw.jsonl"},
        )
        self.artifact_store.append_jsonl(scan_dir / "events.jsonl", scanning_completed)
        run_state.status = "aggregating"
        run_state.current_phase = "aggregating"
        run_state.completed_phases = self._complete_phase(run_state.completed_phases, "scanning")
        run_state.last_event_id = scanning_completed.event_id
        run_state.updated_at = scanning_completed.created_at
        self.artifact_store.write_json(scan_dir / "run_state.json", run_state)

        aggregating_started, event_counter = self._make_event(
            event_counter,
            scan_id=scan_id,
            phase="aggregating",
            event_type="phase_started",
            status="aggregating",
            payload={"raw_finding_count": summary.raw_finding_count},
        )
        self.artifact_store.append_jsonl(scan_dir / "events.jsonl", aggregating_started)

        raw_findings = self._read_raw_findings(scan_dir)
        candidates = self.finding_aggregator.aggregate(scan_id, raw_findings)
        self.artifact_store.write_json(scan_dir / "findings.candidates.json", candidates)
        run_state.last_successful_checkpoint = "findings.candidates.json"
        run_state.last_event_id = aggregating_started.event_id
        run_state.updated_at = self._timestamp()
        self.artifact_store.write_json(scan_dir / "run_state.json", run_state)

        summary.status = "aggregating"
        summary.candidate_finding_count = len(candidates)
        self.artifact_store.write_json(scan_dir / "summary.json", summary)

        aggregating_completed, event_counter = self._make_event(
            event_counter,
            scan_id=scan_id,
            phase="aggregating",
            event_type="phase_completed",
            status="verifying",
            payload={"candidate_count": len(candidates)},
        )
        self.artifact_store.append_jsonl(scan_dir / "events.jsonl", aggregating_completed)
        run_state.status = "verifying"
        run_state.current_phase = "verifying"
        run_state.completed_phases = self._complete_phase(run_state.completed_phases, "aggregating")
        run_state.last_event_id = aggregating_completed.event_id
        run_state.updated_at = aggregating_completed.created_at
        self.artifact_store.write_json(scan_dir / "run_state.json", run_state)

        verifying_started, event_counter = self._make_event(
            event_counter,
            scan_id=scan_id,
            phase="verifying",
            event_type="phase_started",
            status="verifying",
            payload={"candidate_count": len(candidates)},
        )
        self.artifact_store.append_jsonl(scan_dir / "events.jsonl", verifying_started)

        verified = self.verifier_executor.run(
            candidates,
            raw_finding_map=build_raw_finding_map(raw_findings),
            scan_dir=scan_dir,
            task_id_by_interface=self._build_task_id_by_interface(),
        )
        self.artifact_store.write_jsonl(scan_dir / "findings.final.jsonl", verified)
        self.task_manager.next_event_counter = event_counter
        self._apply_verifier_task_statuses(candidates, verified)

        completed_event, event_counter = self._make_event(
            max(event_counter, getattr(self.task_manager, "next_event_counter", event_counter)),
            scan_id=scan_id,
            phase="completed",
            event_type="phase_completed",
            status="completed",
            payload={"verified_finding_count": len(verified)},
        )
        self.artifact_store.append_jsonl(scan_dir / "events.jsonl", completed_event)

        run_state.status = "completed"
        run_state.current_phase = "completed"
        run_state.completed_phases = self._complete_phase(run_state.completed_phases, "verifying")
        run_state.last_successful_checkpoint = "findings.final.jsonl"
        run_state.last_event_id = completed_event.event_id
        run_state.updated_at = completed_event.created_at
        run_state.finished_at = completed_event.created_at
        run_state.last_error = None
        run_state.last_error_category = None
        run_state.last_error_retryable = None
        self.artifact_store.write_json(scan_dir / "run_state.json", run_state)

        summary.status = "completed"
        summary.finished_at = completed_event.created_at
        summary.verified_finding_count = len(verified)
        summary.final_confirmed_count = len([item for item in verified if item.verdict == "confirmed"])
        summary.last_error_category = None
        summary.last_error_retryable = None
        self._refresh_summary_from_tasks(summary, self.task_manager.snapshot())
        self.artifact_store.write_json(scan_dir / "summary.json", summary)
        return candidates, verified, event_counter

    def _run_scanner_stage(
        self,
        *,
        scan_dir: Path,
        request: ScanRequest,
        registry: dict[str, ScannerDefinition],
        event_counter: int,
    ) -> tuple[list[RawFinding], int]:
        self.task_manager.load(scan_dir, scan_id=request.scan_id, next_event_counter=event_counter)
        task_facts_by_id = {item.task_id: item for item in self._read_task_facts(scan_dir)}
        raw_findings = self._read_raw_findings(scan_dir)
        completed_scanners = {(item.task_id, item.scanner_id) for item in raw_findings}

        for task in self.task_manager.snapshot():
            scanners = self._resolve_scanners(task, registry)
            facts = task_facts_by_id.get(task.task_id)

            if facts is None:
                self.task_manager.start_task(
                    task_id=task.task_id,
                    scanner_ids=[scanner.scanner_id for scanner in scanners],
                )
                facts = self._run_checker_pipeline(task=task, project_root=request.project_root)
                self.artifact_store.append_jsonl(scan_dir / "task_facts.jsonl", facts)
                task_facts_by_id[task.task_id] = facts
                self.task_manager.mark_facts_ready(task.task_id)
            elif task.status in {"pending", "running", "failed"}:
                self.task_manager.start_task(
                    task_id=task.task_id,
                    scanner_ids=[scanner.scanner_id for scanner in scanners],
                )
                self.task_manager.mark_facts_ready(task.task_id)

            for scanner in scanners:
                key = (task.task_id, scanner.scanner_id)
                if key in completed_scanners:
                    continue
                finding = self.scanner_executor.run(
                    task=task,
                    facts=facts,
                    scanner=scanner,
                    scan_id=request.scan_id,
                    scan_dir=scan_dir,
                )
                raw_findings.append(finding)
                self.artifact_store.append_jsonl(scan_dir / "findings.raw.jsonl", finding)
                completed_scanners.add(key)
                self.task_manager.mark_scanner_finished(
                    task_id=task.task_id,
                    scanner_id=scanner.scanner_id,
                )

            current_task = self._task_by_id(task.task_id)
            if current_task is not None and current_task.status not in {"completed", "verified", "discarded"}:
                self.task_manager.mark_task_completed(task.task_id)

        return raw_findings, self.task_manager.next_event_counter

    def _apply_verifier_task_statuses(
        self,
        candidates: list[CandidateFinding],
        verified: list[VerifiedFinding],
    ) -> None:
        if self.task_manager.scan_dir is None:
            return
        interface_to_task = {
            task.interface_id: task.task_id
            for task in self.task_manager.snapshot()
        }
        verified_by_interface = {item.interface_id: item for item in verified}
        for candidate in candidates:
            task_id = interface_to_task.get(candidate.interface_id)
            if task_id is None:
                continue
            verified_item = verified_by_interface.get(candidate.interface_id)
            if verified_item is None:
                self.task_manager.mark_task_discarded(task_id, "discarded")
            else:
                self.task_manager.mark_task_verified(task_id, verified_item.verdict)

    def _build_result_payload(
        self,
        *,
        request: ScanRequest,
        registry: dict[str, ScannerDefinition],
        summary: ScanSummary,
        candidates: list[CandidateFinding],
        verified: list[VerifiedFinding],
    ) -> dict[str, Any]:
        return {
            "project_root": request.project_root,
            "requested_categories": request.requested_categories,
            "default_provider": self.settings.llm.provider,
            "registered_scanners": sorted(registry),
            "completed_artifacts": self._completed_artifacts(summary.scan_id),
            "interface_count": summary.interface_count,
            "planned_task_count": summary.planned_task_count,
            "task_count": summary.task_count,
            "task_limit": summary.task_limit,
            "completed_task_count": summary.completed_task_count,
            "failed_task_count": summary.failed_task_count,
            "agent_attempt_count": summary.agent_attempt_count,
            "llm_call_count": summary.llm_call_count,
            "tool_call_count": summary.tool_call_count,
            "estimated_llm_call_count": summary.estimated_llm_call_count,
            "high_cost_run": summary.high_cost_run,
            "cost_warning": summary.cost_warning,
            "provider_preflight_status": summary.provider_preflight_status,
            "raw_finding_count": summary.raw_finding_count,
            "candidate_count": len(candidates),
            "verified_finding_count": len(verified),
            "final_confirmed_count": len([item for item in verified if item.verdict == "confirmed"]),
            "next_phase": "completed",
        }

    def _completed_artifacts(self, scan_id: str) -> list[str]:
        artifacts = [
            "architecture_profile.json",
            "events.jsonl",
            "findings.candidates.json",
            "findings.final.jsonl",
            "findings.raw.jsonl",
            "interfaces.json",
            "provider_preflight.json",
            "run_state.json",
            "scanner_registry.json",
            "script_match.json",
            "summary.json",
            "tasks.json",
            "task_facts.jsonl",
            "validation_report.json",
        ]
        run_dir = self.artifact_store.get_run_dir(scan_id)
        completed = [item for item in artifacts if (run_dir / item).exists()]
        if (run_dir / "agent_runs" / "index.jsonl").exists():
            completed.append("agent_runs/index.jsonl")
        for optional_artifact in (
            "generation_request.json",
            "repair_request.json",
            "discovery_attempts.jsonl",
            "llm_validation_report.json",
        ):
            if (run_dir / optional_artifact).exists():
                completed.append(optional_artifact)
        return completed

    def _reset_run_artifacts(self, scan_dir: Path) -> None:
        self.artifact_store.write_jsonl(scan_dir / "events.jsonl", [])
        self.artifact_store.write_jsonl(scan_dir / "task_facts.jsonl", [])
        self.artifact_store.write_jsonl(scan_dir / "findings.raw.jsonl", [])
        self.artifact_store.write_jsonl(scan_dir / "findings.final.jsonl", [])
        self.artifact_store.write_json(scan_dir / "findings.candidates.json", [])
        agent_runs_dir = scan_dir / "agent_runs"
        if agent_runs_dir.exists():
            for child in agent_runs_dir.iterdir():
                if child.is_dir():
                    shutil.rmtree(child)
                else:
                    child.unlink()
        agent_runs_dir.mkdir(parents=True, exist_ok=True)
        self.artifact_store.write_jsonl(agent_runs_dir / "index.jsonl", [])
        for optional_artifact in (
            "discovery_attempts.jsonl",
            "generation_request.json",
            "repair_request.json",
            "llm_validation_report.json",
            "provider_preflight.json",
        ):
            path = scan_dir / optional_artifact
            if path.exists():
                path.unlink()

    def _select_tasks_for_run(
        self,
        tasks: list[ScanTask],
        *,
        task_limit: int | None,
    ) -> list[ScanTask]:
        if task_limit is None:
            return list(tasks)
        if task_limit < 1:
            raise RuntimeError("task_limit must be >= 1")
        return list(tasks[:task_limit])

    def _apply_task_budget(
        self,
        summary: ScanSummary,
        tasks: list[ScanTask],
        *,
        task_limit: int | None,
    ) -> None:
        selected_tasks = self._select_tasks_for_run(tasks, task_limit=task_limit)
        estimated_scanner_calls = sum(len(task.requested_categories) for task in selected_tasks)
        estimated_verifier_calls = len(selected_tasks)
        estimated_preflight_calls = len(
            _unique_models(
                [
                    self.settings.llm.model,
                    self.settings.llm.verifier_model,
                ]
            )
        )
        estimated_llm_calls = (
            estimated_preflight_calls
            + estimated_scanner_calls
            + estimated_verifier_calls
        )

        summary.planned_task_count = len(tasks)
        summary.task_count = len(selected_tasks)
        summary.task_limit = task_limit
        summary.estimated_preflight_call_count = estimated_preflight_calls
        summary.estimated_scanner_call_count = estimated_scanner_calls
        summary.estimated_verifier_call_count = estimated_verifier_calls
        summary.estimated_llm_call_count = estimated_llm_calls
        summary.high_cost_run = estimated_llm_calls >= self.settings.runtime.budget_high_cost_threshold
        summary.cost_warning = None
        if summary.high_cost_run:
            summary.cost_warning = (
                "estimated_llm_call_count reached the configured high-cost threshold; "
                "consider running a canary with --task-limit first"
            )

    def _run_provider_preflight(
        self,
        *,
        scan_id: str,
        scan_dir: Path,
        run_state: ScanRunState,
        summary: ScanSummary,
        event_counter: int,
        purpose: str,
        models: list[str],
        resume: bool = False,
        rerun: bool = False,
    ) -> int:
        if not self.settings.runtime.online_preflight_enabled:
            report = ProviderPreflightReport(
                provider=self.settings.llm.provider,
                purpose=purpose,
                status="skipped",
                models=models,
                checked_at=self._timestamp(),
            )
            self.artifact_store.write_json(scan_dir / "provider_preflight.json", report)
            summary.provider_preflight_status = report.status
            summary.provider_preflight_checked_at = report.checked_at
            summary.provider_preflight_models = list(report.models)
            run_state.provider_preflight_status = report.status
            self.artifact_store.write_json(scan_dir / "run_state.json", run_state)
            self.artifact_store.write_json(scan_dir / "summary.json", summary)
            return event_counter

        logger = AgentRunLogger(
            artifact_store=self.artifact_store,
            scan_dir=scan_dir,
            scan_id=scan_id,
            role="script_planner",
            agent_name="provider-preflight",
            model=",".join(models),
            tool_profile="provider/preflight",
            allowed_tools=[],
            context={
                "purpose": purpose,
                "provider": self.settings.llm.provider,
                "models": models,
                "resume": resume,
                "rerun": rerun,
            },
        )
        try:
            payload = self.decision_provider.run_preflight(models=models, logger=logger)
        except Exception as exc:
            error_category, retryable = self._classify_failure(exc, phase="preflight")
            logger.finalize_failure(exc, result=None, parse_success=False)
            report = ProviderPreflightReport(
                provider=self.settings.llm.provider,
                purpose=purpose,
                status="failed",
                models=models,
                checked_at=self._timestamp(),
                error_message=str(exc),
                error_category=error_category,
                retryable=retryable,
            )
            self.artifact_store.write_json(scan_dir / "provider_preflight.json", report)
            summary.provider_preflight_status = report.status
            summary.provider_preflight_checked_at = report.checked_at
            summary.provider_preflight_models = list(report.models)
            summary.last_error_category = error_category
            summary.last_error_retryable = retryable
            run_state.provider_preflight_status = report.status
            self.artifact_store.write_json(scan_dir / "summary.json", summary)
            self.artifact_store.write_json(scan_dir / "run_state.json", run_state)
            raise

        logger.finalize_success(payload)
        report = ProviderPreflightReport(
            provider=self.settings.llm.provider,
            purpose=purpose,
            status="passed",
            models=models,
            checked_at=str(payload.get("checked_at") or self._timestamp()),
        )
        self.artifact_store.write_json(scan_dir / "provider_preflight.json", report)
        run_state.last_successful_checkpoint = "provider_preflight.json"
        run_state.provider_preflight_status = report.status
        summary.provider_preflight_status = report.status
        summary.provider_preflight_checked_at = report.checked_at
        summary.provider_preflight_models = list(report.models)
        self.artifact_store.write_json(scan_dir / "run_state.json", run_state)
        self.artifact_store.write_json(scan_dir / "summary.json", summary)
        preflight_completed, next_counter = self._make_event(
            event_counter,
            scan_id=scan_id,
            phase="preflight",
            event_type="phase_completed",
            status="scanning" if purpose != "verify" else "verifying",
            payload={
                "purpose": purpose,
                "models": models,
                "resume": resume,
                "rerun": rerun,
            },
        )
        self.artifact_store.append_jsonl(scan_dir / "events.jsonl", preflight_completed)
        run_state.last_event_id = preflight_completed.event_id
        run_state.updated_at = preflight_completed.created_at
        self.artifact_store.write_json(scan_dir / "run_state.json", run_state)
        return next_counter

    def _classify_failure(self, exc: Exception, *, phase: str) -> tuple[str, bool]:
        if isinstance(exc, ProviderError):
            return exc.category, exc.retryable

        message = str(exc)
        if "discovery validation requires regeneration" in message:
            return "discovery_quality", False

        provider_category, provider_retryable = classify_provider_error(message)
        if provider_category != "provider_request":
            return provider_category, provider_retryable

        if phase == "preflight":
            return "provider_request", False
        if phase == "discovering":
            return "discovery_execution", False
        if phase == "scanning":
            return "scanner_execution", False
        if phase == "verifying":
            return "verification_execution", False
        return "runtime_execution", False

    def _load_registry(self) -> dict[str, ScannerDefinition]:
        loader = getattr(self.registry_loader, "load", None)
        if not callable(loader):
            raise RuntimeError("scanner registry loader is not configured")
        return loader()

    @staticmethod
    def _normalise_categories(values: Sequence[str]) -> list[str]:
        result: list[str] = []
        seen: set[str] = set()
        for value in values:
            cleaned = str(value).strip()
            if not cleaned or cleaned in seen:
                continue
            seen.add(cleaned)
            result.append(cleaned)
        if not result:
            raise RuntimeError("requested_categories must not be empty")
        return result

    @staticmethod
    def _ensure_requested_categories(
        requested_categories: Sequence[str],
        registry: dict[str, ScannerDefinition],
    ) -> None:
        missing = [item for item in requested_categories if item not in registry]
        if missing:
            raise RuntimeError(f"requested scanner categories are not registered: {', '.join(sorted(missing))}")

    def _resolve_scanners(
        self,
        task: ScanTask,
        registry: dict[str, ScannerDefinition],
    ) -> list[ScannerDefinition]:
        scanners: list[ScannerDefinition] = []
        for category in task.requested_categories:
            scanner = registry.get(category)
            if scanner is None:
                raise RuntimeError(f"scanner category is not registered: {category}")
            scanners.append(scanner)
        return scanners

    def _analyze_architecture(self, project_root: str | Path) -> ArchitectureProfile:
        analyzer = getattr(self.architecture_analyzer, "analyze", None)
        if not callable(analyzer):
            raise RuntimeError("architecture analyzer is not configured")
        return analyzer(project_root)

    def _resolve_script(self, project_root: str | Path, architecture: ArchitectureProfile) -> ScriptMatch:
        resolver = getattr(self.discovery_script_resolver, "resolve", None)
        if not callable(resolver):
            raise RuntimeError("discovery script resolver is not configured")
        return resolver(project_root, architecture)

    def _run_discovery(
        self,
        script_path: str | Path,
        project_root: str | Path,
        scan_dir: str | Path,
    ) -> list[InterfaceRecord]:
        runner = getattr(self.discovery_runner, "run", None)
        if not callable(runner):
            raise RuntimeError("discovery runner is not configured")
        return runner(script_path, project_root, scan_dir)

    def _validate_discovery(
        self,
        project_root: str | Path,
        architecture: ArchitectureProfile,
        interfaces: list[InterfaceRecord],
        scan_dir: str | Path,
    ) -> ValidationReport:
        validator = getattr(self.discovery_validator, "validate", None)
        if not callable(validator):
            raise RuntimeError("discovery validator is not configured")
        return validator(project_root, architecture, interfaces, scan_dir)

    def _execute_discovery_with_llm(
        self,
        *,
        scan_id: str,
        project_root: str | Path,
        scan_dir: Path,
        architecture: ArchitectureProfile,
    ) -> _DiscoveryExecutionResult:
        llm_attempt = 0
        repair_attempts = 0
        context_files = self._build_discovery_context_files(project_root, architecture, extra_files=[])

        try:
            current_match = self._resolve_script(project_root, architecture)
            current_kind = "resolved"
            current_attempt = 0
        except FileNotFoundError:
            llm_attempt += 1
            generated = self._generate_discovery_script(
                scan_id=scan_id,
                project_root=project_root,
                architecture=architecture,
                attempt=llm_attempt,
                trigger="resolver_miss",
                context_files=context_files,
            )
            self.artifact_store.write_json(scan_dir / "generation_request.json", generated.request)
            current_match = generated.script_match
            current_kind = "generated"
            current_attempt = llm_attempt

        while True:
            started_at = self._timestamp()
            try:
                interfaces = self._run_discovery(
                    script_path=current_match.path,
                    project_root=project_root,
                    scan_dir=scan_dir,
                )
            except Exception as exc:
                finished_at = self._timestamp()
                self._append_discovery_attempt(
                    scan_dir=scan_dir,
                    attempt=current_attempt,
                    kind=current_kind,
                    script_path=current_match.path,
                    status="runner_failed",
                    started_at=started_at,
                    finished_at=finished_at,
                    runner_success=False,
                    validator_success=None,
                    notes=[str(exc)],
                )
                if repair_attempts >= 1 or llm_attempt >= 2:
                    raise RuntimeError(
                        f"discovery failed after llm retries: {exc}"
                    ) from exc
                llm_report = self._explain_discovery_failure(
                    scan_id=scan_id,
                    trigger="runner_failed",
                    runner_error=str(exc),
                    validation=None,
                    script_path=current_match.path,
                )
                self.artifact_store.write_json(scan_dir / "llm_validation_report.json", llm_report)
                repair_attempts += 1
                llm_attempt += 1
                repaired = self._repair_discovery_script(
                    scan_id=scan_id,
                    project_root=project_root,
                    architecture=architecture,
                    attempt=llm_attempt,
                    trigger="runner_failed",
                    base_script_path=current_match.path,
                    runner_error=str(exc),
                    validation=None,
                    context_files=context_files,
                )
                self.artifact_store.write_json(scan_dir / "repair_request.json", repaired.request)
                current_match = repaired.script_match
                current_kind = "repaired"
                current_attempt = llm_attempt
                continue

            validation = self._validate_discovery(
                project_root=project_root,
                architecture=architecture,
                interfaces=interfaces,
                scan_dir=scan_dir,
            )
            llm_validation: LlmValidationReport | None = None
            if current_kind in {"generated", "repaired"}:
                llm_context_files = self._build_discovery_context_files(
                    project_root,
                    architecture,
                    extra_files=validation.sampled_files,
                    random_seed=f"{scan_id}:{current_kind}:candidate",
                    random_sample_size=3,
                )
                llm_validation = self._validate_discovery_candidate_with_llm(
                    scan_id=scan_id,
                    trigger=f"{current_kind}_candidate_validation",
                    script_path=current_match.path,
                    interfaces=interfaces,
                    validation=validation,
                    context_files=llm_context_files,
                )
                self.artifact_store.write_json(scan_dir / "llm_validation_report.json", llm_validation)
            needs_regeneration = validation.needs_regeneration or bool(
                llm_validation is not None and llm_validation.needs_regeneration
            )
            if not needs_regeneration:
                self._append_discovery_attempt(
                    scan_dir=scan_dir,
                    attempt=current_attempt,
                    kind=current_kind,
                    script_path=current_match.path,
                    status="accepted",
                    started_at=started_at,
                    finished_at=self._timestamp(),
                    runner_success=True,
                    validator_success=True,
                    notes=[
                        "discovery candidate passed validation",
                        *(
                            [f"llm verdict={llm_validation.verdict}"]
                            if llm_validation is not None
                            else []
                        ),
                    ],
                )
                return _DiscoveryExecutionResult(
                    script_match=current_match,
                    interfaces=interfaces,
                    validation=validation,
                )

            self._append_discovery_attempt(
                scan_dir=scan_dir,
                attempt=current_attempt,
                kind=current_kind,
                script_path=current_match.path,
                status="validation_failed",
                started_at=started_at,
                finished_at=self._timestamp(),
                runner_success=True,
                validator_success=False,
                notes=[
                    (
                        "missing="
                        f"{validation.missing}, mismatched={validation.mismatched}, extra={validation.extra}"
                    ),
                    *(
                        [f"llm verdict={llm_validation.verdict}"]
                        if llm_validation is not None
                        else []
                    ),
                ],
            )
            if repair_attempts >= 1 or llm_attempt >= 2:
                raise RuntimeError("discovery validation still requires regeneration after llm retries")
            if llm_validation is None:
                llm_report = self._explain_discovery_failure(
                    scan_id=scan_id,
                    trigger="validation_failed",
                    runner_error=None,
                    validation=validation,
                    script_path=current_match.path,
                )
                self.artifact_store.write_json(scan_dir / "llm_validation_report.json", llm_report)
            repair_attempts += 1
            llm_attempt += 1
            repair_context_files = self._build_discovery_context_files(
                project_root,
                architecture,
                extra_files=validation.sampled_files,
            )
            repaired = self._repair_discovery_script(
                scan_id=scan_id,
                project_root=project_root,
                architecture=architecture,
                attempt=llm_attempt,
                trigger="validation_failed",
                base_script_path=current_match.path,
                runner_error=None,
                validation=validation,
                context_files=repair_context_files,
            )
            self.artifact_store.write_json(scan_dir / "repair_request.json", repaired.request)
            current_match = repaired.script_match
            current_kind = "repaired"
            current_attempt = llm_attempt

    def _generate_discovery_script(
        self,
        *,
        scan_id: str,
        project_root: str | Path,
        architecture: ArchitectureProfile,
        attempt: int,
        trigger: str,
        context_files: list[dict[str, Any]],
    ) -> Any:
        generator = getattr(self.discovery_script_generator, "generate", None)
        if not callable(generator):
            raise RuntimeError("discovery script generator is not configured")
        return generator(
            scan_id=scan_id,
            project_root=project_root,
            architecture=architecture,
            attempt=attempt,
            trigger=trigger,
            context_files=context_files,
        )

    def _repair_discovery_script(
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
    ) -> Any:
        repairer = getattr(self.discovery_script_repairer, "repair", None)
        if not callable(repairer):
            raise RuntimeError("discovery script repairer is not configured")
        return repairer(
            scan_id=scan_id,
            project_root=project_root,
            architecture=architecture,
            attempt=attempt,
            trigger=trigger,
            base_script_path=base_script_path,
            runner_error=runner_error,
            validation=validation,
            context_files=context_files,
        )

    def _explain_discovery_failure(
        self,
        *,
        scan_id: str,
        trigger: str,
        runner_error: str | None,
        validation: ValidationReport | None,
        script_path: str,
    ) -> LlmValidationReport:
        llm_validator = getattr(self.discovery_llm_validator, "explain", None)
        if not callable(llm_validator):
            raise RuntimeError("discovery llm validator is not configured")
        return llm_validator(
            scan_id=scan_id,
            trigger=trigger,
            runner_error=runner_error,
            validation=validation,
            script_path=script_path,
        )

    def _validate_discovery_candidate_with_llm(
        self,
        *,
        scan_id: str,
        trigger: str,
        script_path: str,
        interfaces: list[InterfaceRecord],
        validation: ValidationReport,
        context_files: list[dict[str, Any]],
    ) -> LlmValidationReport:
        llm_validator = getattr(self.discovery_llm_validator, "validate_candidate", None)
        if not callable(llm_validator):
            raise RuntimeError("discovery llm validator.validate_candidate is not configured")
        return llm_validator(
            scan_id=scan_id,
            trigger=trigger,
            script_path=script_path,
            interfaces=interfaces,
            validation=validation,
            context_files=context_files,
        )

    def _append_discovery_attempt(
        self,
        *,
        scan_dir: Path,
        attempt: int,
        kind: str,
        script_path: str,
        status: str,
        started_at: str,
        finished_at: str,
        runner_success: bool | None,
        validator_success: bool | None,
        notes: list[str],
    ) -> None:
        self.artifact_store.append_jsonl(
            scan_dir / "discovery_attempts.jsonl",
            DiscoveryAttemptRecord(
                attempt=attempt,
                kind=kind,
                script_path=script_path,
                status=status,
                started_at=started_at,
                finished_at=finished_at,
                runner_success=runner_success,
                validator_success=validator_success,
                notes=notes,
            ),
        )

    @staticmethod
    def _build_discovery_context_files(
        project_root: str | Path,
        architecture: ArchitectureProfile,
        *,
        extra_files: list[str],
        random_seed: str | None = None,
        random_sample_size: int = 0,
    ) -> list[dict[str, Any]]:
        resolved_project_root = Path(project_root).expanduser().resolve()
        candidates: list[tuple[str, str]] = []
        for path in architecture.api_entrypoints:
            candidates.append((path, "api_entrypoint"))
        for path in extra_files:
            candidates.append((path, "validation_sample"))

        if random_sample_size > 0:
            sampled_files = LeadOrchestrator._select_random_python_files(
                project_root=resolved_project_root,
                excluded_paths=[path for path, _reason in candidates],
                sample_size=random_sample_size,
                random_seed=random_seed,
            )
            for path in sampled_files:
                candidates.append((path, "llm_random_validation_sample"))

        result: list[dict[str, Any]] = []
        seen: set[str] = set()
        max_context_files = 6 if random_sample_size > 0 else 4
        for relative_path, reason in candidates:
            cleaned = str(relative_path).strip()
            if not cleaned or cleaned in seen:
                continue
            seen.add(cleaned)
            absolute_path = resolved_project_root / cleaned
            if not absolute_path.exists():
                continue
            try:
                source = absolute_path.read_text(encoding="utf-8")
            except OSError:
                continue
            truncated = len(source) > 2200
            result.append(
                {
                    "path": cleaned,
                    "reason": reason,
                    "content": source[:2200],
                    "truncated": truncated,
                }
            )
            if len(result) >= max_context_files:
                break
        return result

    @staticmethod
    def _select_random_python_files(
        *,
        project_root: Path,
        excluded_paths: list[str],
        sample_size: int,
        random_seed: str | None,
    ) -> list[str]:
        if sample_size <= 0:
            return []
        excluded = {str(item).strip() for item in excluded_paths if str(item).strip()}
        candidates = [
            str(path.relative_to(project_root))
            for path in iter_python_files(project_root)
            if str(path.relative_to(project_root)) not in excluded
        ]
        if not candidates:
            return []
        seed_value = random_seed or str(project_root)
        seed_int = int(hashlib.sha256(seed_value.encode("utf-8")).hexdigest()[:16], 16)
        picker = random.Random(seed_int)
        shuffled = list(candidates)
        picker.shuffle(shuffled)
        return shuffled[:sample_size]

    def _build_tasks(
        self,
        scan_id: str,
        interfaces: list[InterfaceRecord],
        requested_categories: list[str],
    ) -> list[ScanTask]:
        builder = getattr(self.task_builder, "build", None)
        if not callable(builder):
            raise RuntimeError("task builder is not configured")
        return builder(scan_id, interfaces, requested_categories)

    def _run_checker_pipeline(self, task: ScanTask, project_root: str | Path) -> TaskFacts:
        runner = getattr(self.checker_runner, "run_for_task", None)
        if not callable(runner):
            raise RuntimeError("checker runner is not configured")
        return runner(task, project_root)

    def _read_task_facts(self, scan_dir: Path) -> list[TaskFacts]:
        return [
            TaskFacts.from_dict(item)
            for item in self.artifact_store.read_jsonl(scan_dir / "task_facts.jsonl")
        ]

    def _read_raw_findings(self, scan_dir: Path) -> list[RawFinding]:
        return [
            RawFinding.from_dict(item)
            for item in self.artifact_store.read_jsonl(scan_dir / "findings.raw.jsonl")
        ]

    def _read_candidates(self, scan_dir: Path) -> list[CandidateFinding]:
        path = scan_dir / "findings.candidates.json"
        if not path.exists():
            return []
        payload = self.artifact_store.read_json(path)
        return [CandidateFinding.from_dict(item) for item in payload]

    def _read_verified_findings(self, scan_dir: Path) -> list[VerifiedFinding]:
        return [
            VerifiedFinding.from_dict(item)
            for item in self.artifact_store.read_jsonl(scan_dir / "findings.final.jsonl")
        ]

    def _load_run_state(self, scan_dir: Path) -> ScanRunState | None:
        path = scan_dir / "run_state.json"
        if not path.exists():
            return None
        return ScanRunState.from_dict(self.artifact_store.read_json(path))

    def _load_summary(self, scan_dir: Path) -> ScanSummary | None:
        path = scan_dir / "summary.json"
        if not path.exists():
            return None
        return ScanSummary.from_dict(self.artifact_store.read_json(path))

    def _refresh_summary_from_tasks(self, summary: ScanSummary, tasks: list[ScanTask]) -> None:
        summary.task_count = len(tasks) or summary.task_count
        summary.completed_task_count = len(
            [task for task in tasks if task.status in {"completed", "verified", "discarded"}]
        )
        summary.failed_task_count = len([task for task in tasks if task.status == "failed"])
        agent_runs = self._read_agent_run_records(self.artifact_store.get_run_dir(summary.scan_id))
        summary.agent_attempt_count = len(agent_runs)
        summary.llm_call_count = sum(item.llm_call_count for item in agent_runs)
        summary.tool_call_count = sum(item.tool_call_count for item in agent_runs)

    @staticmethod
    def _count_flat_findings(raw_findings: list[RawFinding]) -> int:
        return sum(len(item.findings) for item in raw_findings)

    def _safe_task_snapshot(self) -> list[ScanTask]:
        try:
            return self.task_manager.snapshot()
        except Exception:
            return []

    def _task_by_id(self, task_id: str) -> ScanTask | None:
        for task in self._safe_task_snapshot():
            if task.task_id == task_id:
                return task
        return None

    def _build_task_id_by_interface(self) -> dict[str, str]:
        return {
            task.interface_id: task.task_id
            for task in self._safe_task_snapshot()
        }

    def _read_agent_run_records(self, scan_dir: Path) -> list[AgentRunRecord]:
        path = scan_dir / "agent_runs" / "index.jsonl"
        if not path.exists():
            return []
        records: list[AgentRunRecord] = []
        for item in self.artifact_store.read_jsonl(path):
            try:
                records.append(AgentRunRecord.from_dict(item))
            except Exception:
                continue
        return records

    def _next_event_counter(self, scan_dir: Path) -> int:
        records = self.artifact_store.read_jsonl(scan_dir / "events.jsonl")
        if not records:
            return 1
        last_event_id = str(records[-1].get("event_id") or "").strip()
        if not last_event_id.startswith("evt-"):
            return len(records) + 1
        try:
            return int(last_event_id.split("-", 1)[1]) + 1
        except ValueError:
            return len(records) + 1

    def _make_event(
        self,
        counter: int,
        *,
        scan_id: str,
        phase: str,
        event_type: str,
        status: str,
        payload: dict[str, Any] | None = None,
    ) -> tuple[ScanEvent, int]:
        event = ScanEvent(
            event_id=f"evt-{counter:04d}",
            scan_id=scan_id,
            phase=phase,
            event_type=event_type,
            status=status,
            created_at=self._timestamp(),
            payload=payload or {},
        )
        return event, counter + 1

    @staticmethod
    def _complete_phase(completed_phases: list[str], phase: str) -> list[str]:
        if phase in completed_phases:
            return list(completed_phases)
        return [*completed_phases, phase]

    @staticmethod
    def _generate_scan_id() -> str:
        return datetime.now(UTC).strftime("scan-%Y%m%d-%H%M%S")

    @staticmethod
    def _timestamp() -> str:
        return datetime.now(UTC).isoformat().replace("+00:00", "Z")


def _unique_models(values: Sequence[str]) -> list[str]:
    result: list[str] = []
    seen: set[str] = set()
    for value in values:
        cleaned = str(value).strip()
        if not cleaned or cleaned in seen:
            continue
        seen.add(cleaned)
        result.append(cleaned)
    return result
