"""Tests for simulation evidence and expected-output analysis."""

from pathlib import Path

from verilog_debugger.diagnostics import (
    DiagnosticCategory,
    DiagnosticReportStatus,
    DiagnosticSeverity,
    analyze_simulation_result,
    combine_diagnostic_reports,
)
from verilog_debugger.engines.simulation import SimulationResult, SimulationStatus


def simulation_result(
    *,
    status: SimulationStatus = SimulationStatus.SUCCEEDED,
    returncode: int | None = 0,
    stdout: str = "",
    stderr: str = "",
    message: str | None = None,
) -> SimulationResult:
    return SimulationResult(
        status=status,
        simulation_file=Path("testbench.vvp"),
        command=("vvp", "testbench.vvp"),
        returncode=returncode,
        stdout=stdout,
        stderr=stderr,
        message=message,
    )


def test_success_without_expectations_does_not_judge_output():
    result = simulation_result(stdout="progress detail\ncustom message")

    report = analyze_simulation_result(result)

    assert report.status is DiagnosticReportStatus.CLEAN
    assert len(report.diagnostics) == 1
    assert report.diagnostics[0].category is DiagnosticCategory.SIMULATION_SUCCESS
    assert report.diagnostics[0].evidence == result.stdout


def test_nonzero_return_code_without_testbench_marker_is_runtime_failure():
    result = simulation_result(
        status=SimulationStatus.FAILED,
        returncode=2,
        stdout="runtime started",
        stderr="vvp internal error",
        message="vvp exited with return code 2.",
    )

    report = analyze_simulation_result(result)

    assert report.status is DiagnosticReportStatus.ISSUES_FOUND
    assert report.diagnostics[0].category is DiagnosticCategory.SIMULATION_RUNTIME
    assert "not identified as an assertion" in report.diagnostics[0].suggested_next_steps[0]
    assert report.diagnostics[0].evidence == "runtime started\nvvp internal error"


def test_assertion_message_is_identified_separately_from_runtime_failure():
    result = simulation_result(
        status=SimulationStatus.FAILED,
        returncode=1,
        stdout="ASSERTION FAILED: expected done=1, got 0",
    )

    report = analyze_simulation_result(result)

    assert report.diagnostics[0].category is DiagnosticCategory.ASSERTION_FAILURE
    assert report.diagnostics[0].severity is DiagnosticSeverity.ERROR
    assert report.diagnostics[0].evidence == result.stdout
    assert not any(
        item.category is DiagnosticCategory.SIMULATION_RUNTIME
        for item in report.diagnostics
    )


def test_testbench_failure_marker_is_detected_even_with_zero_exit_code():
    report = analyze_simulation_result(
        simulation_result(stdout="TEST_FAIL: output mismatch")
    )

    assert report.status is DiagnosticReportStatus.ISSUES_FOUND
    assert report.diagnostics[0].category is DiagnosticCategory.TESTBENCH_FAILURE


def test_fatal_testbench_message_is_not_a_generic_runtime_failure():
    report = analyze_simulation_result(
        simulation_result(
            status=SimulationStatus.FAILED,
            returncode=1,
            stderr="FATAL: tb.v:21: expected ready to be high",
        )
    )

    assert report.diagnostics[0].category is DiagnosticCategory.TESTBENCH_FAILURE


def test_missing_expected_output_marker_includes_actual_evidence():
    result = simulation_result(stdout="reset complete\nDONE")

    report = analyze_simulation_result(
        result,
        expected_markers=("DONE", "PASS"),
    )
    missing = [
        item for item in report.diagnostics
        if item.category is DiagnosticCategory.EXPECTED_OUTPUT_MISSING
    ]

    assert len(missing) == 1
    assert missing[0].expected_output == ("PASS",)
    assert missing[0].actual_output == ("reset complete", "DONE")
    assert missing[0].evidence == result.stdout


def test_exact_expected_lines_report_unexpected_and_missing_output():
    result = simulation_result(stdout="START\nVALUE=4\nEXTRA")

    report = analyze_simulation_result(
        result,
        expected_lines=("START", "VALUE=5", "DONE"),
    )

    categories = [item.category for item in report.diagnostics]
    assert DiagnosticCategory.EXPECTED_OUTPUT_MISSING in categories
    assert DiagnosticCategory.UNEXPECTED_OUTPUT in categories
    assert all(
        item.severity is DiagnosticSeverity.ERROR
        for item in report.diagnostics
        if item.category is not DiagnosticCategory.SIMULATION_SUCCESS
    )
    assert any(item.expected_output == ("VALUE=5", "DONE") for item in report.diagnostics)
    assert any(item.actual_output == ("VALUE=4", "EXTRA") for item in report.diagnostics)


def test_matching_markers_and_lines_produce_no_output_error():
    report = analyze_simulation_result(
        simulation_result(stdout="START\nPASS"),
        expected_markers=("PASS",),
        expected_lines=("START", "PASS"),
    )

    assert report.status is DiagnosticReportStatus.CLEAN
    assert all(
        item.category is DiagnosticCategory.SIMULATION_SUCCESS
        for item in report.diagnostics
    )


def test_empty_stdout_and_stderr_are_preserved_as_empty_evidence():
    result = simulation_result(stdout="", stderr="")

    report = analyze_simulation_result(result)

    assert report.status is DiagnosticReportStatus.CLEAN
    assert report.diagnostics[0].evidence == ""


def test_no_output_expectations_does_not_report_unexpected_stdout():
    report = analyze_simulation_result(simulation_result(stdout="anything at all"))

    assert not any(
        item.category is DiagnosticCategory.UNEXPECTED_OUTPUT
        for item in report.diagnostics
    )


def test_combine_reports_keeps_all_diagnostics_and_aggregates_status():
    compiler_report = analyze_simulation_result(
        simulation_result(stdout="CHECK FAILED")
    )
    clean_report = analyze_simulation_result(simulation_result(stdout="PASS"))

    combined = combine_diagnostic_reports(compiler_report, clean_report)

    assert combined.status is DiagnosticReportStatus.ISSUES_FOUND
    assert len(combined.diagnostics) == 2
    assert combined.diagnostics[0].evidence == "CHECK FAILED"
    assert combined.diagnostics[1].evidence == "PASS"
