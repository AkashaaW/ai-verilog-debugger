"""Unit and Icarus integration tests for evidence-based verification."""

from __future__ import annotations

import json
import shutil
from dataclasses import replace
from pathlib import Path

import pytest

from verilog_debugger.ai.client import AIClientError
from verilog_debugger.ai.generation import TestGenerationAssistant
from verilog_debugger.engines.compilation import CompilationResult, CompilationStatus
from verilog_debugger.engines.simulation import SimulationResult, SimulationStatus
from verilog_debugger.verification.models import (
    CaseOrigin,
    CaseOutcome,
    ComparisonKind,
    ExpectationOrigin,
    ExpectedOutcome,
    SourceFile,
    VerificationCase,
)
from verilog_debugger.verification.reverification import reverify_designs
from verilog_debugger.verification.runner import run_case, run_verification
from verilog_debugger.verification.validation import approve_expectations, validate_case, validate_sources


def make_case(*, expected=None, origin=CaseOrigin.USER, source="module tb; endmodule"):
    return VerificationCase(
        "case-1", "counter behavior", (SourceFile("tb.v", source),), "tb", origin, expected
    )


def compile_result(path: Path, status=CompilationStatus.SUCCEEDED, message=None):
    return CompilationResult(
        status, (path,), "tb", path.with_suffix(".vvp"), ("iverilog",),
        returncode=0 if status is CompilationStatus.SUCCEEDED else 1,
        stderr="syntax error" if message else "", message=message,
    )


def simulation_result(path: Path, *, status=SimulationStatus.SUCCEEDED, stdout="PASS\n", stderr="", returncode=0):
    return SimulationResult(status, path, ("vvp", str(path)), returncode, stdout, stderr)


class FakeClient:
    def __init__(self, response):
        self.response = response
        self.calls = []

    def complete_json(self, **kwargs):
        self.calls.append(kwargs)
        return self.response


def proposal_json(**overrides):
    value = {
        "case_id": "ai-1", "name": "reset behavior", "testbench_filename": "reset_tb.v",
        "testbench_source": "module reset_tb; endmodule", "top_module": "reset_tb",
        "intended_behavior": "Reset clears the output.", "assumptions": ["Reset is active high."],
        "expected_lines": ["PASS"], "expected_markers": [], "uncertainty": "Reset polarity is inferred.",
    }
    value.update(overrides)
    return json.dumps(value)


def test_source_and_case_validation_rejects_paths_duplicates_and_bad_expectations():
    assert validate_sources((SourceFile("../rtl.v", "module x; endmodule"),), label="design")
    assert validate_sources((SourceFile("same.v", "module a; endmodule"), SourceFile("SAME.V", "module b; endmodule")), label="design")
    assert validate_case(make_case(expected=ExpectedOutcome(ExpectationOrigin.USER_PROVIDED)))
    assert validate_case(make_case().__class__("x", "n", (SourceFile("../tb.v", "module tb; endmodule"),), "bad-name"))


def test_valid_case_and_user_approved_expectations():
    case = make_case(expected=ExpectedOutcome(ExpectationOrigin.USER_APPROVED, lines=("PASS",)))
    assert validate_case(case) == ()
    assert case.expected.approved


def test_compile_failure_prevents_simulation(monkeypatch):
    calls = []
    monkeypatch.setattr("verilog_debugger.verification.runner.compile_verilog", lambda paths, **kw: compile_result(paths[0], CompilationStatus.FAILED, "failed"))
    monkeypatch.setattr("verilog_debugger.verification.runner.run_simulation", lambda *a, **kw: calls.append("sim"))
    result = run_case((SourceFile("design.v", "module dut; endmodule"),), make_case())
    assert result.outcome is CaseOutcome.COMPILE_FAILED
    assert result.compilation is not None and result.compilation.stderr == "syntax error"
    assert result.simulation is None
    assert calls == []
    assert result.diagnostics is not None


def test_compilation_timeout_is_preserved_and_simulation_is_skipped(monkeypatch):
    timed_out = CompilationResult(
        CompilationStatus.TIMED_OUT, (Path("design.v"),), "tb", Path("out.vvp"),
        ("iverilog",), stderr="partial compiler output", message="compile timeout",
    )
    monkeypatch.setattr("verilog_debugger.verification.runner.compile_verilog", lambda *a, **k: timed_out)
    monkeypatch.setattr("verilog_debugger.verification.runner.run_simulation", lambda *a, **k: pytest.fail("must not simulate after compile timeout"))
    result = run_case((SourceFile("design.v", "module dut; endmodule"),), make_case())
    assert result.outcome is CaseOutcome.COMPILE_FAILED
    assert result.compilation.status is CompilationStatus.TIMED_OUT
    assert "partial compiler output" in result.compilation.stderr
    assert not result.executed


def test_runner_progress_events_show_compile_then_simulation(monkeypatch):
    events = []
    monkeypatch.setattr("verilog_debugger.verification.runner.compile_verilog", lambda paths, **kw: compile_result(kw["output_file"]))
    monkeypatch.setattr("verilog_debugger.verification.runner.run_simulation", lambda artifact, **kw: simulation_result(artifact))

    result = run_case(
        (SourceFile("design.v", "module dut; endmodule"),),
        make_case(),
        progress_callback=events.append,
    )

    assert result.outcome is CaseOutcome.COMPLETED_WITHOUT_EXPECTATIONS
    assert events == [
        "compilation_started",
        "compilation_finished",
        "simulation_started",
        "simulation_finished",
    ]


def test_successful_execution_without_expectations_is_not_a_verified_pass(monkeypatch):
    monkeypatch.setattr("verilog_debugger.verification.runner.compile_verilog", lambda paths, **kw: compile_result(kw["output_file"]))
    monkeypatch.setattr("verilog_debugger.verification.runner.run_simulation", lambda artifact, **kw: simulation_result(artifact, stdout="unjudged\n"))
    result = run_case((SourceFile("design.v", "module dut; endmodule"),), make_case())
    assert result.outcome is CaseOutcome.COMPLETED_WITHOUT_EXPECTATIONS
    assert result.executed
    assert result.simulation.stdout == "unjudged\n"


def test_ai_expectations_are_not_used_by_runner(monkeypatch):
    seen = {}
    monkeypatch.setattr("verilog_debugger.verification.runner.compile_verilog", lambda paths, **kw: compile_result(kw["output_file"]))
    def simulate(artifact, **kwargs):
        seen.update(kwargs)
        return simulation_result(artifact, stdout="different\n")
    monkeypatch.setattr("verilog_debugger.verification.runner.run_simulation", simulate)
    ai_case = make_case(expected=ExpectedOutcome(ExpectationOrigin.AI_PROPOSED, lines=("PASS",)), origin=CaseOrigin.AI_PROPOSED)
    result = run_case((SourceFile("design.v", "module dut; endmodule"),), ai_case)
    assert result.outcome is CaseOutcome.COMPLETED_WITHOUT_EXPECTATIONS
    assert "expected_lines" not in seen


def test_expectation_mismatch_and_simulation_timeout_are_distinct(monkeypatch):
    monkeypatch.setattr("verilog_debugger.verification.runner.compile_verilog", lambda paths, **kw: compile_result(kw["output_file"]))
    monkeypatch.setattr("verilog_debugger.verification.runner.run_simulation", lambda artifact, **kw: simulation_result(artifact, stdout="WRONG\n"))
    expected = ExpectedOutcome(ExpectationOrigin.USER_PROVIDED, lines=("PASS",))
    assert run_case((SourceFile("design.v", "module dut; endmodule"),), make_case(expected=expected)).outcome is CaseOutcome.EXPECTATIONS_FAILED
    monkeypatch.setattr("verilog_debugger.verification.runner.run_simulation", lambda artifact, **kw: simulation_result(artifact, status=SimulationStatus.TIMED_OUT, stdout="partial", returncode=None))
    timed_out = run_case((SourceFile("design.v", "module dut; endmodule"),), make_case(expected=expected))
    assert timed_out.outcome is CaseOutcome.SIMULATION_FAILED
    assert timed_out.executed
    assert timed_out.simulation.stdout == "partial"


def test_simulator_failure_is_reported_with_runtime_evidence(monkeypatch):
    monkeypatch.setattr("verilog_debugger.verification.runner.compile_verilog", lambda paths, **kw: compile_result(kw["output_file"]))
    monkeypatch.setattr("verilog_debugger.verification.runner.run_simulation", lambda artifact, **kw: simulation_result(artifact, status=SimulationStatus.FAILED, stdout="partial", stderr="runtime error", returncode=2))
    result = run_case((SourceFile("design.v", "module dut; endmodule"),), make_case())
    assert result.outcome is CaseOutcome.SIMULATION_FAILED
    assert result.executed
    assert result.simulation.returncode == 2
    assert result.simulation.stderr == "runtime error"


def test_invalid_case_is_reported_without_running_tools(monkeypatch):
    monkeypatch.setattr("verilog_debugger.verification.runner.compile_verilog", lambda *a, **k: pytest.fail("must not compile"))
    result = run_case((SourceFile("design.v", "module dut; endmodule"),), make_case(source=""))
    assert result.outcome is CaseOutcome.INVALID_CASE
    assert not result.executed
    assert result.errors


@pytest.mark.parametrize("case_id", [None, 42, [], {}, {"nested": []}])
def test_reverification_handles_non_string_and_unhashable_case_ids(case_id):
    malformed_case = replace(make_case(), case_id=case_id)
    report = reverify_designs(
        original_sources=(SourceFile("design.v", "module dut; endmodule"),),
        proposed_sources=(SourceFile("design.v", "module dut; endmodule"),),
        cases=(malformed_case,),
    )
    assert report.baseline.case_results[0].outcome is CaseOutcome.INVALID_CASE
    assert report.candidate.case_results[0].outcome is CaseOutcome.INVALID_CASE
    assert report.comparisons[0].kind is ComparisonKind.NOT_EVALUABLE


@pytest.mark.parametrize("failure", ["success", "compile", "simulation"])
def test_temporary_workspace_is_removed_after_every_execution_path(monkeypatch, failure):
    workspaces = []

    def compile_mock(paths, **kwargs):
        workspace = paths[0].parent
        workspaces.append(workspace)
        status = CompilationStatus.FAILED if failure == "compile" else CompilationStatus.SUCCEEDED
        return compile_result(kwargs["output_file"], status, "compile failure" if status is CompilationStatus.FAILED else None)

    def simulation_mock(artifact, **kwargs):
        assert artifact.parent.exists()
        status = SimulationStatus.FAILED if failure == "simulation" else SimulationStatus.SUCCEEDED
        return simulation_result(artifact, status=status, returncode=1 if status is SimulationStatus.FAILED else 0)

    monkeypatch.setattr("verilog_debugger.verification.runner.compile_verilog", compile_mock)
    monkeypatch.setattr("verilog_debugger.verification.runner.run_simulation", simulation_mock)
    result = run_case((SourceFile("design.v", "module dut; endmodule"),), make_case())

    assert len(workspaces) == 1
    assert not workspaces[0].exists()
    if failure == "compile":
        assert result.outcome is CaseOutcome.COMPILE_FAILED
    elif failure == "simulation":
        assert result.outcome is CaseOutcome.SIMULATION_FAILED
    else:
        assert result.outcome is CaseOutcome.COMPLETED_WITHOUT_EXPECTATIONS


def test_multiple_design_and_testbench_sources_are_compiled_together(monkeypatch):
    observed = []

    def compile_mock(paths, **kwargs):
        observed.extend((path.name, path.read_text(encoding="utf-8")) for path in paths)
        return compile_result(kwargs["output_file"])

    monkeypatch.setattr("verilog_debugger.verification.runner.compile_verilog", compile_mock)
    monkeypatch.setattr("verilog_debugger.verification.runner.run_simulation", lambda artifact, **kw: simulation_result(artifact))
    case = VerificationCase(
        "multi", "multiple files",
        (SourceFile("tb_top.v", "module tb; endmodule"), SourceFile("tb_helpers.sv", "module helper; endmodule")),
        "tb",
    )
    result = run_case(
        (SourceFile("dut.v", "module dut; endmodule"), SourceFile("dut_helpers.sv", "module helper_dut; endmodule")),
        case,
    )

    assert result.simulation is not None
    assert {name for name, _ in observed} == {"dut.v", "dut_helpers.sv", "tb_top.v", "tb_helpers.sv"}
    assert len(observed) == 4


def test_missing_simulation_runtime_is_returned_without_claiming_execution(monkeypatch):
    monkeypatch.setattr("verilog_debugger.verification.runner.compile_verilog", lambda paths, **kw: compile_result(kw["output_file"]))
    monkeypatch.setattr(
        "verilog_debugger.verification.runner.run_simulation",
        lambda artifact, **kw: SimulationResult(
            SimulationStatus.RUNTIME_NOT_FOUND,
            artifact,
            ("vvp", str(artifact)),
            message="vvp missing",
        ),
    )
    result = run_case((SourceFile("design.v", "module dut; endmodule"),), make_case())
    assert result.outcome is CaseOutcome.SIMULATION_FAILED
    assert result.simulation.message == "vvp missing"
    assert not result.executed


def test_design_and_testbench_filename_collision_is_rejected(monkeypatch):
    monkeypatch.setattr("verilog_debugger.verification.runner.compile_verilog", lambda *a, **k: pytest.fail("must not compile"))
    result = run_case(
        (SourceFile("shared.v", "module dut; endmodule"),),
        make_case(source="module tb; endmodule").__class__(
            "case-1", "collision", (SourceFile("SHARED.V", "module tb; endmodule"),), "tb"
        ),
    )
    assert result.outcome is CaseOutcome.INVALID_CASE
    assert any("filenames must be unique" in error for error in result.errors)


def test_each_case_gets_a_distinct_workspace_and_all_evidence_is_returned(monkeypatch):
    workspaces = []
    def compile_mock(paths, **kwargs):
        workspaces.append(paths[0].parent)
        return compile_result(kwargs["output_file"])
    monkeypatch.setattr("verilog_debugger.verification.runner.compile_verilog", compile_mock)
    monkeypatch.setattr("verilog_debugger.verification.runner.run_simulation", lambda artifact, **kw: simulation_result(artifact))
    run = run_verification((SourceFile("design.v", "module dut; endmodule"),), (make_case(), make_case().__class__("case-2", "other", (SourceFile("tb.v", "module tb; endmodule"),), "tb")))
    assert len(set(workspaces)) == 2
    assert all(result.compilation is not None and result.simulation is not None and result.diagnostics is not None for result in run.case_results)
    assert len(run.executed_cases) == 2 and not run.skipped_cases


def test_ai_test_generation_returns_unexecuted_unapproved_validated_proposal():
    client = FakeClient(proposal_json())
    proposal = TestGenerationAssistant(client).generate(design_sources=(SourceFile("dut.v", "module dut; endmodule"),))
    assert proposal.case.origin is CaseOrigin.AI_PROPOSED
    assert proposal.case.expected.origin is ExpectationOrigin.AI_PROPOSED
    assert not proposal.case.expected.approved and not proposal.executed
    assert validate_case(proposal.case) == ()
    approved = approve_expectations(proposal.case)
    assert approved.expected.origin is ExpectationOrigin.USER_APPROVED
    assert approved.expected.approved
    assert client.calls and "schema" in client.calls[0]


def test_ai_test_generation_rejects_malformed_and_unsafe_proposals():
    with pytest.raises(AIClientError):
        TestGenerationAssistant(FakeClient("not json")).generate(design_sources=(SourceFile("dut.v", "module dut; endmodule"),))
    with pytest.raises(AIClientError, match="filename"):
        TestGenerationAssistant(FakeClient(proposal_json(testbench_filename="../evil.v"))).generate(design_sources=(SourceFile("dut.v", "module dut; endmodule"),))


def test_reverification_reports_regression_and_preserves_original_source(monkeypatch):
    def fake_compile(paths, **kwargs):
        return compile_result(kwargs["output_file"])
    monkeypatch.setattr("verilog_debugger.verification.runner.compile_verilog", fake_compile)
    def fake_simulate(artifact, **kwargs):
        design = (artifact.parent / "design.v").read_text(encoding="utf-8")
        return simulation_result(artifact, stdout="PASS\n" if "good" in design else "WRONG\n")
    monkeypatch.setattr("verilog_debugger.verification.runner.run_simulation", fake_simulate)
    original_text = "module dut; // good\nendmodule"
    case = make_case(expected=ExpectedOutcome(ExpectationOrigin.USER_PROVIDED, lines=("PASS",)))
    report = reverify_designs(
        original_sources=(SourceFile("design.v", original_text),),
        proposed_sources=(SourceFile("design.v", "module dut; // changed\nendmodule"),),
        cases=(case,),
    )
    assert report.baseline.case_results[0].outcome is CaseOutcome.EXPECTATIONS_SATISFIED
    assert report.candidate.case_results[0].outcome is CaseOutcome.EXPECTATIONS_FAILED
    assert report.comparisons[0].kind is ComparisonKind.REGRESSION
    assert report.baseline.design_sources[0].content == original_text


def test_reverification_reports_improvement_and_missing_expectations_as_unevaluable(monkeypatch):
    monkeypatch.setattr("verilog_debugger.verification.runner.compile_verilog", lambda paths, **kw: compile_result(kw["output_file"]))
    def simulate(artifact, **kwargs):
        design_text = (artifact.parent / "design.v").read_text(encoding="utf-8")
        return simulation_result(artifact, stdout="PASS\n" if "fixed" in design_text else "BROKEN\n")
    monkeypatch.setattr("verilog_debugger.verification.runner.run_simulation", simulate)
    case = make_case(expected=ExpectedOutcome(ExpectationOrigin.USER_PROVIDED, lines=("PASS",)))
    report = reverify_designs(
        original_sources=(SourceFile("design.v", "module dut; broken endmodule"),),
        proposed_sources=(SourceFile("design.v", "module dut; // fixed\nendmodule"),),
        cases=(case,),
    )
    assert report.comparisons[0].kind is ComparisonKind.IMPROVEMENT
    unjudged = reverify_designs(
        original_sources=(SourceFile("design.v", "module dut; // fixed\nendmodule"),),
        proposed_sources=(SourceFile("design.v", "module dut; // fixed\nendmodule"),),
        cases=(make_case(),),
    )
    assert unjudged.comparisons[0].kind is ComparisonKind.NOT_EVALUABLE


def test_same_outcome_comparison_explains_that_tool_evidence_may_differ(monkeypatch):
    monkeypatch.setattr("verilog_debugger.verification.runner.compile_verilog", lambda paths, **kw: compile_result(kw["output_file"]))

    def simulate(artifact, **kwargs):
        design_text = (artifact.parent / "design.v").read_text(encoding="utf-8")
        return simulation_result(artifact, stdout="BASELINE_WRONG\n" if "baseline" in design_text else "CANDIDATE_WRONG\n")

    monkeypatch.setattr("verilog_debugger.verification.runner.run_simulation", simulate)
    case = make_case(expected=ExpectedOutcome(ExpectationOrigin.USER_PROVIDED, lines=("PASS",)))
    report = reverify_designs(
        original_sources=(SourceFile("design.v", "// baseline\nmodule dut; endmodule"),),
        proposed_sources=(SourceFile("design.v", "// candidate\nmodule dut; endmodule"),),
        cases=(case,),
    )

    comparison = report.comparisons[0]
    assert comparison.kind is ComparisonKind.UNCHANGED
    assert comparison.baseline.simulation.stdout != comparison.candidate.simulation.stdout
    assert "outcome category" in comparison.reason
    assert "evidence may differ" in comparison.reason


def test_expectation_mismatch_retains_expected_and_actual_output_evidence(monkeypatch):
    monkeypatch.setattr("verilog_debugger.verification.runner.compile_verilog", lambda paths, **kw: compile_result(kw["output_file"]))
    monkeypatch.setattr("verilog_debugger.verification.runner.run_simulation", lambda artifact, **kw: simulation_result(artifact, stdout="ACTUAL_VALUE\n"))
    case = make_case(expected=ExpectedOutcome(ExpectationOrigin.USER_PROVIDED, lines=("EXPECTED_VALUE",)))

    result = run_case((SourceFile("design.v", "module dut; endmodule"),), case)

    mismatch = next(
        item for item in result.diagnostics.diagnostics
        if item.category.value == "expected_output_missing"
    )
    assert mismatch.expected_output == ("EXPECTED_VALUE",)
    assert mismatch.actual_output == ("ACTUAL_VALUE",)
    assert "ACTUAL_VALUE" in result.simulation.stdout


@pytest.mark.skipif(shutil.which("iverilog") is None or shutil.which("vvp") is None, reason="Icarus Verilog and vvp are required")
def test_real_icarus_verification_compiles_runs_and_checks_expectation():
    design = SourceFile("dut.v", "module dut(output wire value); assign value = 1'b1; endmodule")
    bench = SourceFile("dut_tb.v", 'module dut_tb; wire value; dut d(value); initial begin #1; if (value !== 1\'b1) $fatal(1, "bad"); $display("PASS"); $finish; end endmodule')
    case = VerificationCase("real", "real compile and run", (bench,), "dut_tb", expected=ExpectedOutcome(ExpectationOrigin.USER_PROVIDED, markers=("PASS",)))
    result = run_case((design,), case)
    assert result.outcome is CaseOutcome.EXPECTATIONS_SATISFIED
    assert result.compilation.returncode == 0
    assert result.simulation.returncode == 0 and "PASS" in result.simulation.stdout

