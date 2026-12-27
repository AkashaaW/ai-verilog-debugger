"""Public API for compiler and simulation diagnostics."""

from verilog_debugger.diagnostics.compiler import analyze_compilation_result
from verilog_debugger.diagnostics.models import (
    Diagnostic,
    DiagnosticCategory,
    DiagnosticReport,
    DiagnosticReportStatus,
    DiagnosticSeverity,
)
from verilog_debugger.diagnostics.simulation import analyze_simulation_result


def combine_diagnostic_reports(*reports: DiagnosticReport) -> DiagnosticReport:
    """Combine reports without discarding any diagnostic evidence."""
    diagnostics = tuple(
        diagnostic
        for report in reports
        for diagnostic in report.diagnostics
    )
    if any(item.severity is DiagnosticSeverity.ERROR for item in diagnostics):
        status = DiagnosticReportStatus.ISSUES_FOUND
    elif any(item.severity is DiagnosticSeverity.WARNING for item in diagnostics):
        status = DiagnosticReportStatus.WARNINGS
    else:
        status = DiagnosticReportStatus.CLEAN
    return DiagnosticReport(status=status, diagnostics=diagnostics)


__all__ = [
    "Diagnostic",
    "DiagnosticCategory",
    "DiagnosticReport",
    "DiagnosticReportStatus",
    "DiagnosticSeverity",
    "analyze_compilation_result",
    "analyze_simulation_result",
    "combine_diagnostic_reports",
]
