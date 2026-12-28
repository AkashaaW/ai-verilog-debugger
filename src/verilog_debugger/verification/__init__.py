"""Evidence-based automated test execution and re-verification."""

from verilog_debugger.verification.models import (
    CaseComparison,
    CaseOrigin,
    CaseOutcome,
    CaseResult,
    ComparisonKind,
    ExpectationOrigin,
    ExpectedOutcome,
    ReverificationReport,
    SourceFile,
    VerificationCase,
    VerificationRun,
    WaveformArtifact,
)
from verilog_debugger.verification.reverification import reverify_designs
from verilog_debugger.verification.runner import run_case, run_verification
from verilog_debugger.verification.validation import approve_expectations, validate_case, validate_sources
from verilog_debugger.verification.waveforms import collect_waveforms

__all__ = [
    "CaseComparison", "CaseOrigin", "CaseOutcome", "CaseResult", "ComparisonKind",
    "ExpectationOrigin", "ExpectedOutcome", "ReverificationReport", "SourceFile",
    "VerificationCase", "VerificationRun", "reverify_designs", "run_case",
    "run_verification", "approve_expectations", "validate_case", "validate_sources",
    "WaveformArtifact", "collect_waveforms",
]
