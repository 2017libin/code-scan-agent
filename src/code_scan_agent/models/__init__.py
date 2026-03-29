"""Structured data contracts for scan artifacts."""

from .base import ArtifactModel, ModelValidationError, serialize_artifact
from .discovery import (
    ArchitectureProfile,
    DiscoveryAttemptRecord,
    DiscoveryGenerationRequest,
    DiscoveryRepairRequest,
    LlmValidationReport,
    ScanRequest,
    ScannerDefinition,
    ScriptCapability,
    ScriptMatch,
    ValidationReport,
)
from .finding import CandidateFinding, RawFinding, VerifiedFinding
from .interface import CodeSpan, EvidenceRef, InterfaceRecord, TaskTarget
from .runtime import (
    AgentRunRecord,
    ProviderPreflightReport,
    ScanEvent,
    ScanRunState,
    ScanSummary,
    TaskFailureRecord,
)
from .task import ScanTask, TaskFacts
from .verdict import RepairResult, ScannerDecision, VerifierDecision

__all__ = [
    "AgentRunRecord",
    "ArchitectureProfile",
    "ArtifactModel",
    "CandidateFinding",
    "CodeSpan",
    "DiscoveryAttemptRecord",
    "DiscoveryGenerationRequest",
    "DiscoveryRepairRequest",
    "EvidenceRef",
    "InterfaceRecord",
    "LlmValidationReport",
    "ModelValidationError",
    "ProviderPreflightReport",
    "RawFinding",
    "RepairResult",
    "ScanEvent",
    "ScanRequest",
    "ScanRunState",
    "ScanSummary",
    "ScanTask",
    "ScannerDecision",
    "ScannerDefinition",
    "ScriptCapability",
    "ScriptMatch",
    "TaskFailureRecord",
    "TaskFacts",
    "TaskTarget",
    "ValidationReport",
    "VerifiedFinding",
    "VerifierDecision",
    "serialize_artifact",
]
