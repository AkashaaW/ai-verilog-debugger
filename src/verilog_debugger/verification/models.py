"""Immutable models for evidence-based verification workflows."""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum

from verilog_debugger.diagnostics.models import DiagnosticReport
from verilog_debugger.engines.compilation import CompilationResult
from verilog_debugger.engines.simulation import SimulationResult, SimulationStatus


class CaseOrigin(str, Enum):
    USER = "user"
    AI_PROPOSED = "ai_proposed"


class ExpectationOrigin(str, Enum):
    USER_PROVIDED = "user_provided"
    AI_PROPOSED = "ai_proposed"
    USER_APPROVED = "user_approved"


class CaseOutcome(str, Enum):
    INVALID_CASE = "invalid_case"
    COMPILE_FAILED = "compile_failed"
    SIMULATION_FAILED = "simulation_failed"
    EXPECTATIONS_FAILED = "expectations_failed"
    EXPECTATIONS_SATISFIED = "expectations_satisfied"
    COMPLETED_WITHOUT_EXPECTATIONS = "completed_without_expectations"


class ComparisonKind(str, Enum):
    IMPROVEMENT = "improvement"
    REGRESSION = "regression"
    UNCHANGED = "unchanged"
    NOT_EVALUABLE = "not_evaluable"


@dataclass(frozen=True)
class SourceFile:
    """A named source file held as text; runners never edit the original."""

    filename: str
    content: str


@dataclass(frozen=True)
class WaveformArtifact:
    """VCD content preserved after a verification workspace is removed."""

    filename: str
    content: bytes
    valid: bool
    error: str | None = None

    @property
    def size_bytes(self) -> int:
        return len(self.content)


@dataclass(frozen=True)
class ExpectedOutcome:
    """Optional stdout checks and their explicit provenance."""

    origin: ExpectationOrigin
    lines: tuple[str, ...] = ()
    markers: tuple[str, ...] = ()

    @property
    def approved(self) -> bool:
        """Whether these expectations may be used to judge an execution."""
        return self.origin in (ExpectationOrigin.USER_PROVIDED, ExpectationOrigin.USER_APPROVED)


@dataclass(frozen=True)
class VerificationCase:
    """A testbench and optional, provenance-tracked output expectations."""

    case_id: str
    name: str
    testbench_sources: tuple[SourceFile, ...]
    top_module: str
    origin: CaseOrigin = CaseOrigin.USER
    expected: ExpectedOutcome | None = None
    timeout_seconds: float = 30.0


@dataclass(frozen=True)
class CaseResult:
    """Actual tool evidence and outcome for one case."""

    case: VerificationCase
    outcome: CaseOutcome
    compilation: CompilationResult | None = None
    simulation: SimulationResult | None = None
    diagnostics: DiagnosticReport | None = None
    errors: tuple[str, ...] = ()
    waveforms: tuple[WaveformArtifact, ...] = ()
    waveform_errors: tuple[str, ...] = ()

    @property
    def executed(self) -> bool:
        """True only when a simulator process was started."""
        return self.simulation is not None and (
            self.simulation.returncode is not None
            or self.simulation.status
            in (
                SimulationStatus.TIMED_OUT,
                SimulationStatus.FAILED,
                SimulationStatus.SUCCEEDED,
                SimulationStatus.WAVEFORM_NOT_GENERATED,
            )
        )


@dataclass(frozen=True)
class VerificationRun:
    """Results for selected cases against one immutable source snapshot."""

    design_sources: tuple[SourceFile, ...]
    case_results: tuple[CaseResult, ...]

    @property
    def executed_cases(self) -> tuple[CaseResult, ...]:
        return tuple(result for result in self.case_results if result.executed)

    @property
    def skipped_cases(self) -> tuple[CaseResult, ...]:
        return tuple(result for result in self.case_results if not result.executed)


@dataclass(frozen=True)
class CaseComparison:
    """Outcome delta for one case run against baseline and candidate designs."""

    case_id: str
    kind: ComparisonKind
    baseline: CaseResult | None
    candidate: CaseResult | None
    reason: str


@dataclass(frozen=True)
class ReverificationReport:
    """Independent baseline/candidate runs plus evidence-derived comparisons."""

    baseline: VerificationRun
    candidate: VerificationRun
    comparisons: tuple[CaseComparison, ...]

