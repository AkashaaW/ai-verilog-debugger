"""Tests for compiler message classification and location parsing."""

from pathlib import Path

import pytest

from verilog_debugger.diagnostics import (
    DiagnosticCategory,
    DiagnosticReportStatus,
    DiagnosticSeverity,
    analyze_compilation_result,
)
from verilog_debugger.engines.compilation import CompilationResult, CompilationStatus


def compilation_result(
    *,
    status: CompilationStatus = CompilationStatus.FAILED,
    stdout: str = "",
    stderr: str = "",
    message: str | None = None,
) -> CompilationResult:
    return CompilationResult(
        status=status,
        source_files=(Path("design.v"),),
        top_module=None,
        output_file=Path("design.vvp"),
        command=("iverilog",),
        returncode=0 if status is CompilationStatus.SUCCEEDED else 1,
        stdout=stdout,
        stderr=stderr,
        message=message,
    )


@pytest.mark.parametrize(
    ("message", "category"),
    [
        ("top.v:12: syntax error", DiagnosticCategory.COMPILER_SYNTAX),
        (
            "top.v:8: error: Unable to bind wire/reg/memory `missing' in `top'",
            DiagnosticCategory.UNDEFINED_IDENTIFIER,
        ),
        (
            "top.v:5: error: port data is not a port of dut.",
            DiagnosticCategory.PORT_CONNECTION,
        ),
        ("top.v:2: Unknown module type: missing_leaf", DiagnosticCategory.MODULE_NOT_FOUND),
        ("top.v:4: invalid expression", DiagnosticCategory.INVALID_EXPRESSION),
        ("top.v:9: error: duplicate declaration for net signal", DiagnosticCategory.DECLARATION),
    ],
)
def test_common_compiler_errors_are_classified(message, category):
    report = analyze_compilation_result(compilation_result(stderr=message))

    assert report.status is DiagnosticReportStatus.ISSUES_FOUND
    assert report.diagnostics[0].category is category
    assert report.diagnostics[0].severity is DiagnosticSeverity.ERROR
    assert report.diagnostics[0].evidence == message


def test_windows_source_location_is_extracted_and_original_line_is_kept():
    raw_line = r"C:\hdl project\counter.v:27: error: syntax error"

    report = analyze_compilation_result(compilation_result(stderr=raw_line))
    diagnostic = report.diagnostics[0]

    assert diagnostic.source_file == Path(r"C:\hdl project\counter.v")
    assert diagnostic.line_number == 27
    assert diagnostic.evidence == raw_line


def test_warning_is_distinguished_from_error():
    message = "counter.v:6: warning: Port data expects 1 bits, got 8."

    report = analyze_compilation_result(
        compilation_result(status=CompilationStatus.SUCCEEDED, stderr=message)
    )

    assert report.status is DiagnosticReportStatus.WARNINGS
    assert report.diagnostics[0].category is DiagnosticCategory.PORT_WIDTH_WARNING
    assert report.diagnostics[0].severity is DiagnosticSeverity.WARNING
    assert report.diagnostics[0].message == "warning: Port data expects 1 bits, got 8."


@pytest.mark.parametrize(
    ("message", "category"),
    [
        (
            "top.v:4: warning: implicit definition of wire 'missing'",
            DiagnosticCategory.IMPLICIT_NET_WARNING,
        ),
        (
            "top.v:7: warning: signal state is not driven",
            DiagnosticCategory.SIGNAL_USAGE_WARNING,
        ),
    ],
)
def test_common_warning_types_get_specific_categories(message, category):
    report = analyze_compilation_result(
        compilation_result(status=CompilationStatus.SUCCEEDED, stderr=message)
    )

    assert report.status is DiagnosticReportStatus.WARNINGS
    assert report.diagnostics[0].category is category
    assert report.diagnostics[0].severity is DiagnosticSeverity.WARNING


def test_failed_compile_with_only_warning_still_reports_failure():
    report = analyze_compilation_result(
        compilation_result(stderr="top.v:6: warning: width mismatch")
    )

    assert report.status is DiagnosticReportStatus.ISSUES_FOUND
    assert any(
        item.category is DiagnosticCategory.COMPILER_WARNING
        for item in report.diagnostics
    )
    assert any(
        item.category is DiagnosticCategory.COMPILER_ERROR
        for item in report.diagnostics
    )


def test_multiple_messages_and_unknown_compiler_output_are_preserved():
    first = "top.v:3: syntax error"
    second = "vendor elaborator detail: unexpected token sequence"
    report = analyze_compilation_result(
        compilation_result(stderr=f"{first}\n{second}")
    )

    assert len(report.diagnostics) == 2
    assert report.diagnostics[0].category is DiagnosticCategory.COMPILER_SYNTAX
    assert report.diagnostics[1].category is DiagnosticCategory.UNKNOWN_COMPILER_MESSAGE
    assert report.diagnostics[1].severity is DiagnosticSeverity.ERROR
    assert report.diagnostics[1].evidence == second


def test_empty_failed_compiler_output_still_reports_failure():
    report = analyze_compilation_result(
        compilation_result(message="Icarus exited unsuccessfully.")
    )

    assert report.status is DiagnosticReportStatus.ISSUES_FOUND
    assert report.diagnostics[0].category is DiagnosticCategory.COMPILER_ERROR
    assert report.diagnostics[0].evidence == ""
    assert "unsuccessfully" in report.diagnostics[0].message


def test_empty_successful_compiler_output_reports_information():
    report = analyze_compilation_result(
        compilation_result(status=CompilationStatus.SUCCEEDED)
    )

    assert report.status is DiagnosticReportStatus.CLEAN
    assert report.diagnostics[0].category is DiagnosticCategory.COMPILATION_SUCCESS
    assert report.diagnostics[0].severity is DiagnosticSeverity.INFORMATION


def test_compiler_execution_problem_is_not_misclassified_as_syntax():
    result = compilation_result(
        status=CompilationStatus.TIMED_OUT,
        stderr="partial output",
        message="Compilation exceeded timeout.",
    )

    report = analyze_compilation_result(result)

    assert report.diagnostics[0].category is DiagnosticCategory.COMPILER_EXECUTION
    assert report.diagnostics[0].evidence == "partial output"
    assert report.diagnostics[0].message == "Compilation exceeded timeout."
