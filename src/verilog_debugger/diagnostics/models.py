"""Shared diagnostic models."""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
from pathlib import Path


class DiagnosticSeverity(str, Enum):
    """User-facing importance of a diagnostic."""

    ERROR = "error"
    WARNING = "warning"
    INFORMATION = "information"


class DiagnosticCategory(str, Enum):
    """Known compiler, simulation, and expected-output issue categories."""

    COMPILATION_SUCCESS = "compilation_success"
    COMPILER_EXECUTION = "compiler_execution"
    COMPILER_SYNTAX = "compiler_syntax"
    UNDEFINED_IDENTIFIER = "undefined_identifier"
    PORT_CONNECTION = "port_connection"
    MODULE_NOT_FOUND = "module_not_found"
    INVALID_EXPRESSION = "invalid_expression"
    DECLARATION = "declaration"
    COMPILER_WARNING = "compiler_warning"
    IMPLICIT_NET_WARNING = "implicit_net_warning"
    PORT_WIDTH_WARNING = "port_width_warning"
    SIGNAL_USAGE_WARNING = "signal_usage_warning"
    COMPILER_ERROR = "compiler_error"
    UNKNOWN_COMPILER_MESSAGE = "unknown_compiler_message"
    SIMULATION_SUCCESS = "simulation_success"
    SIMULATION_INPUT = "simulation_input"
    SIMULATION_RUNTIME = "simulation_runtime"
    SIMULATION_TIMEOUT = "simulation_timeout"
    TESTBENCH_FAILURE = "testbench_failure"
    ASSERTION_FAILURE = "assertion_failure"
    WAVEFORM_FAILURE = "waveform_failure"
    EXPECTED_OUTPUT_MISSING = "expected_output_missing"
    UNEXPECTED_OUTPUT = "unexpected_output"


class DiagnosticReportStatus(str, Enum):
    """Overall status derived from the diagnostics in a report."""

    CLEAN = "clean"
    WARNINGS = "warnings"
    ISSUES_FOUND = "issues_found"


@dataclass(frozen=True)
class Diagnostic:
    """One explanation that retains the relevant original tool evidence."""

    category: DiagnosticCategory
    severity: DiagnosticSeverity
    summary: str
    message: str
    evidence: str = ""
    source_file: Path | None = None
    line_number: int | None = None
    expected_output: tuple[str, ...] | None = None
    actual_output: tuple[str, ...] | None = None
    suggested_next_steps: tuple[str, ...] = ()


@dataclass(frozen=True)
class DiagnosticReport:
    """One or more diagnostics and their aggregate status."""

    status: DiagnosticReportStatus
    diagnostics: tuple[Diagnostic, ...]


def make_report(diagnostics: tuple[Diagnostic, ...]) -> DiagnosticReport:
    """Create a report with a status derived from diagnostic severities."""
    if any(item.severity is DiagnosticSeverity.ERROR for item in diagnostics):
        status = DiagnosticReportStatus.ISSUES_FOUND
    elif any(item.severity is DiagnosticSeverity.WARNING for item in diagnostics):
        status = DiagnosticReportStatus.WARNINGS
    else:
        status = DiagnosticReportStatus.CLEAN
    return DiagnosticReport(status=status, diagnostics=diagnostics)
