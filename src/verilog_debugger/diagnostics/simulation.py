"""Analysis of structured simulation results and optional output expectations."""

from __future__ import annotations

import re
from difflib import SequenceMatcher
from typing import Sequence

from verilog_debugger.diagnostics.models import (
    Diagnostic,
    DiagnosticCategory,
    DiagnosticReport,
    DiagnosticSeverity,
    make_report,
)
from verilog_debugger.engines.simulation import SimulationResult, SimulationStatus


_ASSERTION_FAILURE = re.compile(
    r"\bassert(?:ion)?\s+(?:failed|failure|error|violation)\b|\$fatal\b|\$error\b",
    re.IGNORECASE,
)
_TESTBENCH_FAILURE = re.compile(
    r"^\s*(?:TEST[_ ]?FAIL(?:ED|URE)?\b|FAIL(?:ED|URE)?\b|MISMATCH\b|"
    r"CHECK FAILED\b|FATAL\s*:|\$error\b)"
    r"|\b(?:testbench|verification)\b.*\b(?:fail(?:ed|ure)?|mismatch)\b",
    re.IGNORECASE,
)


def _output_diagnostics(
    expected_lines: tuple[str, ...],
    actual_lines: tuple[str, ...],
    evidence: str,
) -> list[Diagnostic]:
    """Report exact-line insertions, deletions, and replacements."""
    diagnostics: list[Diagnostic] = []
    matcher = SequenceMatcher(a=expected_lines, b=actual_lines, autojunk=False)
    for operation, expected_start, expected_end, actual_start, actual_end in matcher.get_opcodes():
        if operation == "equal":
            continue

        missing = expected_lines[expected_start:expected_end]
        unexpected = actual_lines[actual_start:actual_end]
        if missing:
            diagnostics.append(
                Diagnostic(
                    category=DiagnosticCategory.EXPECTED_OUTPUT_MISSING,
                    severity=DiagnosticSeverity.ERROR,
                    summary="Expected output line(s) were missing or differed.",
                    message="Expected line(s): " + repr(missing),
                    evidence=evidence,
                    expected_output=missing,
                    actual_output=actual_lines,
                    suggested_next_steps=(
                        "Check the testbench stimulus and the design behavior for these lines.",
                    ),
                )
            )
        if unexpected:
            diagnostics.append(
                Diagnostic(
                    category=DiagnosticCategory.UNEXPECTED_OUTPUT,
                    severity=DiagnosticSeverity.ERROR,
                    summary="Unexpected simulation output line(s) were produced.",
                    message="Unexpected line(s): " + repr(unexpected),
                    evidence=evidence,
                    expected_output=expected_lines,
                    actual_output=unexpected,
                    suggested_next_steps=(
                        "Review these lines and update the testbench or expected output if appropriate.",
                    ),
                )
            )
    return diagnostics


def analyze_simulation_result(
    result: SimulationResult,
    *,
    expected_markers: Sequence[str] | None = None,
    expected_lines: Sequence[str] | None = None,
) -> DiagnosticReport:
    """Analyse runtime evidence and optional expected stdout.

    Markers are substring checks and do not make unrelated lines unexpected.
    Supplying expected lines enables an exact ordered line comparison and
    reports both missing and unexpected lines. With no expectations, stdout is
    evidence only and is never judged as incorrect.
    """
    diagnostics: list[Diagnostic] = []
    output = result.stdout
    output_lines = tuple(output.splitlines())
    combined_output = "\n".join(part for part in (result.stdout, result.stderr) if part)
    failed_lines = tuple(
        line
        for line in combined_output.splitlines()
        if _ASSERTION_FAILURE.search(line) or _TESTBENCH_FAILURE.search(line)
    )

    for line in failed_lines:
        assertion = bool(_ASSERTION_FAILURE.search(line))
        diagnostics.append(
            Diagnostic(
                category=(
                    DiagnosticCategory.ASSERTION_FAILURE
                    if assertion
                    else DiagnosticCategory.TESTBENCH_FAILURE
                ),
                severity=DiagnosticSeverity.ERROR,
                summary=(
                    "A testbench assertion or fatal check reported failure."
                    if assertion
                    else "The testbench output indicates a verification failure."
                ),
                message=line.strip(),
                evidence=line,
                suggested_next_steps=(
                    "Inspect the assertion or failure message and the corresponding stimulus and outputs.",
                ),
            )
        )

    process_failed = (
        result.status is SimulationStatus.FAILED
        or (result.returncode is not None and result.returncode != 0)
    )
    if result.status is SimulationStatus.TIMED_OUT:
        diagnostics.append(
            Diagnostic(
                category=DiagnosticCategory.SIMULATION_TIMEOUT,
                severity=DiagnosticSeverity.ERROR,
                summary="The simulation exceeded its time limit.",
                message=result.message or "Simulation timed out.",
                evidence=combined_output,
                suggested_next_steps=(
                    "Check for an unbounded testbench process or increase the timeout if the run is expected to be long.",
                ),
            )
        )
    elif result.status in (
        SimulationStatus.INPUT_ERROR,
        SimulationStatus.RUNTIME_NOT_FOUND,
        SimulationStatus.EXECUTION_ERROR,
    ):
        diagnostics.append(
            Diagnostic(
                category=DiagnosticCategory.SIMULATION_INPUT
                if result.status is SimulationStatus.INPUT_ERROR
                else DiagnosticCategory.SIMULATION_RUNTIME,
                severity=DiagnosticSeverity.ERROR,
                summary=f"Simulation could not run: {result.status.value}.",
                message=result.message or f"Simulation ended with status {result.status.value}.",
                evidence=combined_output,
                suggested_next_steps=(
                    "Resolve the artifact, runtime, or process execution problem and retry.",
                ),
            )
        )
    elif result.status is SimulationStatus.WAVEFORM_NOT_GENERATED:
        diagnostics.append(
            Diagnostic(
                category=DiagnosticCategory.WAVEFORM_FAILURE,
                severity=DiagnosticSeverity.ERROR,
                summary="The requested waveform was not generated.",
                message=result.message or "The expected VCD file was not generated.",
                evidence=combined_output,
                suggested_next_steps=(
                    "Check that the testbench calls $dumpfile and $dumpvars and that its dump path matches the expected path.",
                ),
            )
        )
    elif process_failed and not failed_lines:
        diagnostics.append(
            Diagnostic(
                category=DiagnosticCategory.SIMULATION_RUNTIME,
                severity=DiagnosticSeverity.ERROR,
                summary="The simulation process failed without a recognized testbench failure marker.",
                message=(
                    result.message
                    or f"Simulation process returned code {result.returncode}."
                ),
                evidence=combined_output,
                suggested_next_steps=(
                    "Review the runtime output and process return code; the failure was not identified as an assertion.",
                ),
            )
        )
    elif result.status is SimulationStatus.SUCCEEDED and not failed_lines:
        diagnostics.append(
            Diagnostic(
                category=DiagnosticCategory.SIMULATION_SUCCESS,
                severity=DiagnosticSeverity.INFORMATION,
                summary="The simulation process completed successfully.",
                message=(
                    "The runtime returned success."
                    if expected_markers is None and expected_lines is None
                    else "The runtime returned success; supplied output expectations are checked below."
                ),
                evidence=combined_output,
            )
        )

    if expected_markers is not None:
        for marker in expected_markers:
            if marker and marker not in output:
                diagnostics.append(
                    Diagnostic(
                        category=DiagnosticCategory.EXPECTED_OUTPUT_MISSING,
                        severity=DiagnosticSeverity.ERROR,
                        summary="An expected output marker was not found.",
                        message=f"Expected marker {marker!r} was not present in stdout.",
                        evidence=output,
                        expected_output=(marker,),
                        actual_output=output_lines,
                        suggested_next_steps=(
                            "Check whether the testbench reached the code that prints this marker.",
                        ),
                    )
                )

    if expected_lines is not None:
        diagnostics.extend(
            _output_diagnostics(tuple(expected_lines), output_lines, output)
        )

    return make_report(tuple(diagnostics))
