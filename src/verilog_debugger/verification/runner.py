"""Run verification cases using isolated workspaces and existing engines."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from tempfile import TemporaryDirectory

from verilog_debugger.diagnostics import (
    DiagnosticReport,
    DiagnosticSeverity,
    analyze_compilation_result,
    analyze_simulation_result,
    combine_diagnostic_reports,
)
from verilog_debugger.engines import (
    CompilationResult,
    SimulationResult,
    compile_verilog,
    run_simulation,
)
from verilog_debugger.verification.models import (
    CaseOutcome,
    CaseResult,
    SourceFile,
    VerificationCase,
    VerificationRun,
    WaveformArtifact,
)
from verilog_debugger.verification.validation import validate_case, validate_sources
from verilog_debugger.verification.waveforms import collect_waveforms


def _write_sources(directory: Path, sources: tuple[SourceFile, ...]) -> tuple[Path, ...]:
    paths: list[Path] = []
    for source in sources:
        path = directory / source.filename
        path.write_text(source.content, encoding="utf-8")
        paths.append(path)
    return tuple(paths)


def _case_result(
    case: VerificationCase,
    outcome: CaseOutcome,
    *,
    compilation: CompilationResult | None = None,
    simulation: SimulationResult | None = None,
    diagnostics: DiagnosticReport | None = None,
    errors: tuple[str, ...] = (),
    waveforms: tuple[WaveformArtifact, ...] = (),
    waveform_errors: tuple[str, ...] = (),
) -> CaseResult:
    return CaseResult(
        case,
        outcome,
        compilation,
        simulation,
        diagnostics,
        errors,
        waveforms,
        waveform_errors,
    )


def run_case(
    design_sources: tuple[SourceFile, ...],
    case: VerificationCase,
    *,
    progress_callback: Callable[[str], None] | None = None,
) -> CaseResult:
    """Compile and, only after success, simulate one case in a fresh temp dir."""
    errors = validate_sources(design_sources, label="design") + validate_case(case)
    combined_names = [source.filename.casefold() for source in design_sources + case.testbench_sources if isinstance(source, SourceFile)]
    if len(combined_names) != len(set(combined_names)):
        errors += ("Design and testbench source filenames must be unique within a case.",)
    if errors:
        return _case_result(case, CaseOutcome.INVALID_CASE, errors=errors)

    try:
        with TemporaryDirectory(prefix="verilog-verification-") as temporary:
            workspace = Path(temporary)
            paths = _write_sources(workspace, design_sources + case.testbench_sources)
            artifact = workspace / "simulation.vvp"
            if progress_callback is not None:
                progress_callback("compilation_started")
            compilation = compile_verilog(
                paths,
                output_file=artifact,
                top_module=case.top_module,
                timeout_seconds=case.timeout_seconds,
            )
            if progress_callback is not None:
                progress_callback("compilation_finished")
            compilation_report = analyze_compilation_result(compilation)
            if not compilation.succeeded:
                return _case_result(
                    case,
                    CaseOutcome.COMPILE_FAILED,
                    compilation=compilation,
                    diagnostics=compilation_report,
                    errors=((compilation.message,) if compilation.message else ()),
                )

            if progress_callback is not None:
                progress_callback("simulation_started")
            simulation = run_simulation(
                artifact,
                timeout_seconds=case.timeout_seconds,
                working_directory=workspace,
            )
            if progress_callback is not None:
                progress_callback("simulation_finished")
            waveforms, waveform_errors = collect_waveforms(
                workspace,
                process_output="\n".join((simulation.stdout, simulation.stderr)),
            )
            approved = case.expected if case.expected is not None and case.expected.approved else None
            simulation_report = analyze_simulation_result(
                simulation,
                expected_markers=approved.markers if approved and approved.markers else None,
                expected_lines=approved.lines if approved and approved.lines else None,
            )
            report = combine_diagnostic_reports(compilation_report, simulation_report)
            expectation_categories = {
                "expected_output_missing",
                "unexpected_output",
            }
            if not simulation.succeeded or any(
                item.severity is DiagnosticSeverity.ERROR for item in simulation_report.diagnostics
                if item.category.value not in expectation_categories
            ):
                outcome = CaseOutcome.SIMULATION_FAILED
            elif approved is None:
                outcome = CaseOutcome.COMPLETED_WITHOUT_EXPECTATIONS
            elif any(
                item.category.value in expectation_categories
                for item in simulation_report.diagnostics
            ):
                outcome = CaseOutcome.EXPECTATIONS_FAILED
            else:
                outcome = CaseOutcome.EXPECTATIONS_SATISFIED
            sim_error = (simulation.message,) if simulation.message and not simulation.succeeded else ()
            return _case_result(
                case,
                outcome,
                compilation=compilation,
                simulation=simulation,
                diagnostics=report,
                errors=sim_error,
                waveforms=waveforms,
                waveform_errors=waveform_errors,
            )
    except (OSError, ValueError) as exc:
        return _case_result(case, CaseOutcome.INVALID_CASE, errors=(f"Could not prepare case workspace: {exc}",))


def run_verification(
    design_sources: tuple[SourceFile, ...],
    cases: tuple[VerificationCase, ...],
) -> VerificationRun:
    """Run selected cases independently against one source snapshot."""
    id_counts: dict[str, int] = {}
    for case in cases:
        if isinstance(case.case_id, str):
            id_counts[case.case_id] = id_counts.get(case.case_id, 0) + 1
    results = tuple(
        _case_result(case, CaseOutcome.INVALID_CASE, errors=(f"Duplicate case_id {case.case_id!r} in this verification run.",))
        if isinstance(case.case_id, str) and id_counts.get(case.case_id, 0) > 1
        else run_case(design_sources, case)
        for case in cases
    )
    return VerificationRun(
        design_sources=design_sources,
        case_results=results,
    )

