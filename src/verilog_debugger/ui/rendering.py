"""Reusable Streamlit views for backend results and current upload state."""

from __future__ import annotations

import streamlit as st

from verilog_debugger.ai.generation import GeneratedTestProposal
from verilog_debugger.ai.models import AIAnalysis
from verilog_debugger.diagnostics.models import DiagnosticReport
from verilog_debugger.engines.compilation import CompilationResult
from verilog_debugger.engines.simulation import SimulationResult
from verilog_debugger.verification.models import CaseResult, SourceFile, VerificationRun, WaveformArtifact
from verilog_debugger.ui.controller import waveform_download_data


def render_source_summary(label: str, sources: tuple[SourceFile, ...]) -> None:
    """Show validated upload names and sizes without interpreting them as paths."""
    st.markdown(f"**{label}** · {len(sources)} file(s)")
    if not sources:
        st.caption("No files selected.")
        return
    for source in sources:
        st.markdown(f"`{source.filename}` · {len(source.content.encode('utf-8')):,} bytes")


def render_upload_errors(errors: tuple[str, ...]) -> None:
    """Display upload validation errors as actionable input feedback."""
    for error in errors:
        st.error(error)


def render_compilation_result(result: CompilationResult) -> None:
    """Render compiler status and captured process evidence."""
    if result.succeeded:
        st.success("Compilation completed.")
    else:
        st.error(f"Compilation {result.status.value}: {result.message or 'No additional message.'}")
    st.caption(f"Return code: {result.returncode} · Duration: {result.duration_seconds}")
    st.code(" ".join(result.command) or "No compiler command was started.", language="text")
    if result.stdout:
        st.markdown("**Compiler stdout**")
        st.code(result.stdout, language="text")
    if result.stderr:
        st.markdown("**Compiler stderr**")
        st.code(result.stderr, language="text")


def render_simulation_result(result: SimulationResult) -> None:
    """Render simulator status and captured process evidence."""
    if result.succeeded:
        st.success("Simulation completed.")
    else:
        st.error(f"Simulation {result.status.value}: {result.message or 'No additional message.'}")
    st.caption(f"Return code: {result.returncode} · Duration: {result.duration_seconds}")
    if result.stdout:
        st.markdown("**Simulation stdout**")
        st.code(result.stdout, language="text")
    if result.stderr:
        st.markdown("**Simulation stderr**")
        st.code(result.stderr, language="text")


def render_waveforms(
    waveforms: tuple[WaveformArtifact, ...],
    errors: tuple[str, ...] = (),
) -> None:
    """Show preserved VCD files and offer downloads without affecting status."""
    st.markdown("**Waveform files**")
    if not waveforms and not errors:
        st.info("No VCD files were detected for this simulation.")
        return
    for index, waveform in enumerate(waveforms):
        st.write(f"`{waveform.filename}` - {waveform.size_bytes:,} bytes")
        download = waveform_download_data(waveform)
        if download is None:
            st.warning(f"{waveform.filename} is unavailable for download: {waveform.error or 'invalid VCD content'}")
            continue
        filename, content, mime = download
        st.download_button(
            f"Download {filename}",
            data=content,
            file_name=filename,
            mime=mime,
            key=f"download-waveform-{index}-{filename}",
        )
    for error in errors:
        st.warning(error)


def render_diagnostic_report(report: DiagnosticReport) -> None:
    """Render structured diagnostics with severity and original evidence."""
    st.markdown(f"**Diagnostic status:** `{report.status.value}`")
    if not report.diagnostics:
        st.caption("No diagnostics were reported.")
        return
    for diagnostic in report.diagnostics:
        with st.expander(f"{diagnostic.severity.value.title()}: {diagnostic.summary}"):
            st.write(diagnostic.message)
            if diagnostic.evidence:
                st.code(diagnostic.evidence, language="text")
            if diagnostic.expected_output is not None:
                st.write("Expected output:", diagnostic.expected_output)
            if diagnostic.actual_output is not None:
                st.write("Actual output:", diagnostic.actual_output)


def render_ai_analysis(analysis: AIAnalysis) -> None:
    """Render AI interpretation separately from compiler/simulator evidence."""
    st.info("AI explanation only. This section does not set verification status.")
    st.write(analysis.summary)
    st.caption(f"Confidence: {analysis.confidence.value} - Uncertainty: {analysis.uncertainty}")
    for issue in analysis.issues:
        with st.expander(issue.title):
            st.write(issue.explanation)
            if issue.likely_causes:
                st.markdown("**Likely causes**")
                for cause in issue.likely_causes:
                    st.markdown(f"- {cause}")
            for reference in issue.evidence_references:
                st.caption(f"Evidence {reference.reference_id}: {reference.quote}")
            for correction in issue.suggested_corrections:
                st.markdown(f"**Suggestion for {correction.target}:** {correction.suggested_change}")
                st.caption(correction.rationale)


def render_test_proposal(proposal: GeneratedTestProposal) -> None:
    """Render a generated testbench proposal as advisory, unexecuted content."""
    case = proposal.case
    st.caption("AI-proposed · Not executed or verified")
    st.markdown("**Intended behavior**")
    st.write(proposal.intended_behavior)
    st.markdown("**Assumptions**")
    if proposal.assumptions:
        for assumption in proposal.assumptions:
            st.markdown(f"- {assumption}")
    else:
        st.caption("No assumptions supplied.")
    st.markdown("**Uncertainty**")
    st.write(proposal.uncertainty)
    st.markdown(f"**Top-level module:** `{case.top_module}`")
    for source in case.testbench_sources:
        st.markdown(f"**Testbench source: `{source.filename}`**")
        st.code(source.content, language="verilog")
    st.markdown("**Proposed expectations · Not approved**")
    if case.expected is None:
        st.caption("No expected output was proposed.")
    else:
        if case.expected.lines:
            st.markdown("Exact output lines")
            st.code("\n".join(case.expected.lines), language="text")
        if case.expected.markers:
            st.markdown("Output markers")
            st.code("\n".join(case.expected.markers), language="text")


def render_verification_run(run: VerificationRun) -> None:
    """Render actual per-case outcomes and available tool evidence."""
    st.caption(f"Executed cases: {len(run.executed_cases)} - Cases without a simulator run: {len(run.skipped_cases)}")
    for result in run.case_results:
        with st.expander(f"{result.case.name}: {result.outcome.value}"):
            if result.errors:
                for error in result.errors:
                    st.error(error)
            if result.compilation is not None:
                render_compilation_result(result.compilation)
            if result.simulation is not None:
                render_simulation_result(result.simulation)
                render_waveforms(result.waveforms, result.waveform_errors)
            if result.diagnostics is not None:
                render_diagnostic_report(result.diagnostics)


def render_case_overview(result: CaseResult) -> None:
    """Show independent execution and verification status at a glance."""
    compilation = "Not run" if result.compilation is None else (
        "Passed" if result.compilation.succeeded else result.compilation.status.value.replace("_", " ").title()
    )
    simulation = "Not run" if result.simulation is None else (
        "Passed" if result.simulation.succeeded else result.simulation.status.value.replace("_", " ").title()
    )
    outcome = result.outcome.value.replace("_", " ").title()
    compile_col, simulation_col, verification_col = st.columns(3)
    compile_col.metric("Compilation", compilation)
    simulation_col.metric("Simulation", simulation)
    verification_col.metric("Verification outcome", outcome)
    st.caption("These indicators come from Icarus Verilog, VVP, and the configured expected-output checks.")
