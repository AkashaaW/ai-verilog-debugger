"""Tests for AI and re-verification orchestration in the UI controller."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from verilog_debugger.ai import AIAnalysis, AIClientError, Confidence
from verilog_debugger.diagnostics.models import (
    Diagnostic,
    DiagnosticCategory,
    DiagnosticSeverity,
    make_report,
)
from verilog_debugger.engines.compilation import CompilationResult, CompilationStatus
from verilog_debugger.engines.simulation import SimulationResult, SimulationStatus
from verilog_debugger.ui import controller
from verilog_debugger.ui.controller import (
    AIControllerError,
    execute_test_proposals,
    explain_diagnostics,
    generate_testbench_proposal,
    reverify_candidate_design,
)
from verilog_debugger.verification.models import (
    CaseOrigin,
    CaseOutcome,
    CaseResult,
    ExpectationOrigin,
    ExpectedOutcome,
    ReverificationReport,
    SourceFile,
    VerificationCase,
    VerificationRun,
)


class FakeClient:
    def __init__(self, response: str | Exception) -> None:
        self.response = response
        self.calls: list[dict[str, object]] = []

    def complete_json(self, *, instructions, input_json, schema) -> str:
        self.calls.append({"instructions": instructions, "input_json": input_json, "schema": schema})
        if isinstance(self.response, Exception):
            raise self.response
        return self.response


def analysis_json() -> str:
    return json.dumps({
        "summary": "The supplied tool evidence shows a syntax diagnostic.",
        "issues": [{
            "title": "Syntax diagnostic",
            "explanation": "Icarus reported the quoted syntax error.",
            "likely_causes": ["Check the indicated statement."],
            "evidence_references": [{"reference_id": "C1", "quote": "syntax error near token"}],
            "suggested_corrections": [],
        }],
        "confidence": "medium",
        "uncertainty": "The source context may be incomplete.",
        "verification_status": "not_assessed_by_ai",
    })


def proposal_json() -> str:
    return json.dumps({
        "case_id": "ai-reset-check",
        "name": "Reset behavior",
        "testbench_filename": "reset_tb.v",
        "testbench_source": "module reset_tb; initial $display(\"RESET_PASS\"); endmodule",
        "top_module": "reset_tb",
        "intended_behavior": "Check reset output.",
        "assumptions": ["Reset is active high."],
        "expected_lines": ["RESET_PASS"],
        "expected_markers": [],
        "uncertainty": "Reset timing is inferred from the supplied context.",
    })


def generated_proposal():
    return generate_testbench_proposal(
        (SourceFile("dut.v", "module dut; endmodule"),),
        client=FakeClient(proposal_json()),
    )


def test_explanation_builds_compiler_and_simulation_reports_and_uses_injected_client(monkeypatch):
    compiler_evidence = "syntax error near token"
    simulation_evidence = "assertion failed at time 20"
    compilation_report = make_report((Diagnostic(
        DiagnosticCategory.COMPILER_SYNTAX, DiagnosticSeverity.ERROR,
        "Syntax error", compiler_evidence, evidence=compiler_evidence,
    ),))
    observed_compilation = []
    monkeypatch.setattr(controller, "analyze_compilation_result", lambda result: observed_compilation.append(result) or compilation_report)
    monkeypatch.setattr(controller, "analyze_simulation_result", lambda result, **kwargs: make_report((Diagnostic(
        DiagnosticCategory.ASSERTION_FAILURE, DiagnosticSeverity.ERROR,
        "Assertion failure", simulation_evidence, evidence=simulation_evidence,
    ),)))
    compilation = CompilationResult(CompilationStatus.FAILED, (), None, None, ("iverilog",), returncode=1)
    simulation = SimulationResult(SimulationStatus.FAILED, Path("run.vvp"), ("vvp",), returncode=1)
    case = VerificationCase("user-case", "User case", (SourceFile("tb.v", "module tb; endmodule"),), "tb")
    case_result = CaseResult(case, CaseOutcome.SIMULATION_FAILED, compilation, simulation)
    client = FakeClient(analysis_json())
    sources = (SourceFile("dut.v", "module dut; endmodule"),)

    analysis = explain_diagnostics(sources, case_result=case_result, client=client)

    assert isinstance(analysis, AIAnalysis)
    assert analysis.confidence is Confidence.MEDIUM
    assert analysis.verification_status == "not_assessed_by_ai"
    assert observed_compilation == [compilation]
    payload = json.loads(client.calls[0]["input_json"])
    assert [report["kind"] for report in payload["diagnostic_reports"]] == ["compilation", "simulation"]
    assert payload["source_files"][0]["content"] == sources[0].content


def test_explanation_maps_missing_credentials_without_leaking_error(monkeypatch):
    def missing_key():
        raise AIClientError("configuration", "GEMINI_API_KEY is missing; secret=do-not-show")
    monkeypatch.setattr(controller.GeminiClient, "from_environment", missing_key)

    with pytest.raises(AIControllerError) as raised:
        explain_diagnostics((SourceFile("dut.v", "module dut; endmodule"),))

    assert raised.value.category == "missing_credentials"
    assert "GEMINI_API_KEY" in str(raised.value)
    assert "do-not-show" not in str(raised.value)


def test_explanation_rejects_empty_request_without_source_or_diagnostic_evidence():
    with pytest.raises(AIControllerError, match="Provide source files or compiler/simulation evidence") as raised:
        explain_diagnostics(client=FakeClient(analysis_json()))
    assert raised.value.category == "invalid_input"


def test_explanation_maps_malformed_and_provider_errors_to_safe_categories():
    sources = (SourceFile("dut.v", "module dut; endmodule"),)
    with pytest.raises(AIControllerError) as malformed:
        explain_diagnostics(sources, client=FakeClient("not json"))
    assert malformed.value.category == "malformed_response"

    with pytest.raises(AIControllerError) as provider:
        explain_diagnostics(sources, client=FakeClient(AIClientError("rate_limit", "secret provider detail")))
    assert provider.value.category == "provider_failure"
    assert "secret provider detail" not in str(provider.value)


def test_generation_returns_unexecuted_unapproved_proposal_and_uses_injected_client():
    client = FakeClient(proposal_json())
    proposal = generate_testbench_proposal(
        (SourceFile("dut.v", "module dut; endmodule"),),
        design_context="Active-high reset.",
        client=client,
    )

    assert proposal.case.origin is CaseOrigin.AI_PROPOSED
    assert proposal.case.expected.origin is ExpectationOrigin.AI_PROPOSED
    assert not proposal.case.expected.approved and not proposal.executed
    assert client.calls and "Active-high reset" in client.calls[0]["input_json"]


def test_generation_maps_malformed_and_provider_failures_safely():
    sources = (SourceFile("dut.v", "module dut; endmodule"),)
    with pytest.raises(AIControllerError) as malformed:
        generate_testbench_proposal(sources, client=FakeClient("{}"))
    assert malformed.value.category == "malformed_response"

    with pytest.raises(AIControllerError) as provider:
        generate_testbench_proposal(sources, client=FakeClient(AIClientError("authentication", "secret detail")))
    assert provider.value.category == "provider_failure"
    assert "secret detail" not in str(provider.value)


def test_generation_maps_missing_credentials_and_configuration_errors(monkeypatch):
    sources = (SourceFile("dut.v", "module dut; endmodule"),)

    def missing_key():
        raise AIClientError("configuration", "GEMINI_API_KEY=secret-value")

    monkeypatch.setattr(controller.GeminiClient, "from_environment", missing_key)
    with pytest.raises(AIControllerError) as missing:
        generate_testbench_proposal(sources)
    assert missing.value.category == "missing_credentials"
    assert "secret-value" not in str(missing.value)

    def bad_configuration():
        raise AIClientError("configuration", "invalid timeout with secret-value")

    monkeypatch.setattr(controller.GeminiClient, "from_environment", bad_configuration)
    with pytest.raises(AIControllerError) as configuration:
        generate_testbench_proposal(sources)
    assert configuration.value.category == "configuration"
    assert "secret-value" not in str(configuration.value)


def test_execute_proposals_preserves_unapproved_expectations_and_delegates(monkeypatch):
    proposal = generated_proposal()
    observed = {}
    expected_run = VerificationRun((SourceFile("dut.v", "module dut; endmodule"),), ())
    def fake_run(design_sources, cases):
        observed.update(design=design_sources, cases=cases)
        return expected_run
    monkeypatch.setattr(controller, "run_verification", fake_run)

    result = execute_test_proposals(
        (SourceFile("dut.v", "module dut; endmodule"),), (proposal,)
    )

    assert result is expected_run
    assert observed["cases"] == (proposal.case,)
    assert observed["cases"][0].expected.origin is ExpectationOrigin.AI_PROPOSED
    assert proposal.case.expected.origin is ExpectationOrigin.AI_PROPOSED


def test_ai_proposed_expectations_only_affect_verification_after_explicit_approval(monkeypatch):
    proposal = generated_proposal()

    def compile_success(paths, **kwargs):
        return CompilationResult(
            CompilationStatus.SUCCEEDED,
            tuple(paths),
            kwargs["top_module"],
            kwargs["output_file"],
            ("iverilog",),
            returncode=0,
        )

    def simulate_success(artifact, **kwargs):
        return SimulationResult(
            SimulationStatus.SUCCEEDED,
            artifact,
            ("vvp", str(artifact)),
            returncode=0,
            stdout="RESET_PASS\n",
        )

    monkeypatch.setattr("verilog_debugger.verification.runner.compile_verilog", compile_success)
    monkeypatch.setattr("verilog_debugger.verification.runner.run_simulation", simulate_success)
    design = (SourceFile("dut.v", "module dut; endmodule"),)

    unapproved_run = execute_test_proposals(design, (proposal,))
    approved_run = execute_test_proposals(
        design,
        (proposal,),
        approved_expectation_case_ids=(proposal.case.case_id,),
    )

    assert unapproved_run.case_results[0].outcome is CaseOutcome.COMPLETED_WITHOUT_EXPECTATIONS
    assert approved_run.case_results[0].outcome is CaseOutcome.EXPECTATIONS_SATISFIED
    assert proposal.case.expected.origin is ExpectationOrigin.AI_PROPOSED


def test_execute_proposals_approves_expectations_only_for_explicit_case_ids(monkeypatch):
    proposal = generated_proposal()
    captured = []
    monkeypatch.setattr(controller, "run_verification", lambda design, cases: captured.extend(cases) or VerificationRun(design, ()))

    execute_test_proposals(
        (SourceFile("dut.v", "module dut; endmodule"),),
        (proposal,),
        approved_expectation_case_ids=(proposal.case.case_id,),
    )

    assert captured[0].expected.origin is ExpectationOrigin.USER_APPROVED
    assert captured[0].expected.approved
    assert proposal.case.expected.origin is ExpectationOrigin.AI_PROPOSED


def test_execute_proposals_rejects_approval_for_unselected_or_non_ai_expectation():
    proposal = generated_proposal()
    with pytest.raises(AIControllerError) as raised:
        execute_test_proposals(
            (SourceFile("dut.v", "module dut; endmodule"),), (proposal,),
            approved_expectation_case_ids=("not-selected",),
        )
    assert raised.value.category == "invalid_input"


def test_execute_proposals_rejects_invalid_selected_case_and_duplicate_approval_ids():
    design = (SourceFile("dut.v", "module dut; endmodule"),)
    with pytest.raises(AIControllerError) as invalid_case:
        execute_test_proposals(design, (object(),))
    assert invalid_case.value.category == "invalid_input"

    malformed_case = VerificationCase([], "Malformed ID", (), "tb")
    with pytest.raises(AIControllerError) as malformed_id:
        execute_test_proposals(design, (malformed_case,))
    assert malformed_id.value.category == "invalid_input"

    proposal = generated_proposal()
    with pytest.raises(AIControllerError) as duplicate_approval:
        execute_test_proposals(
            design,
            (proposal,),
            approved_expectation_case_ids=(proposal.case.case_id, proposal.case.case_id),
        )
    assert duplicate_approval.value.category == "invalid_input"


def test_execute_proposals_rejects_approval_requested_for_already_approved_expectations():
    case = VerificationCase(
        "already-approved",
        "User-authored expectations",
        (SourceFile("tb.v", "module tb; endmodule"),),
        "tb",
        expected=ExpectedOutcome(ExpectationOrigin.USER_PROVIDED, lines=("PASS",)),
    )
    with pytest.raises(AIControllerError) as raised:
        execute_test_proposals(
            (SourceFile("dut.v", "module dut; endmodule"),),
            (case,),
            approved_expectation_case_ids=(case.case_id,),
        )
    assert raised.value.category == "invalid_input"


def test_candidate_reverification_delegates_same_selected_cases_and_explicit_approval(monkeypatch):
    proposal = generated_proposal()
    original = (SourceFile("dut.v", "module dut; // original\nendmodule"),)
    candidate = (SourceFile("dut.v", "module dut; // candidate\nendmodule"),)
    observed = {}
    expected_report = ReverificationReport(VerificationRun(original, ()), VerificationRun(candidate, ()), ())
    def fake_reverify(**kwargs):
        observed.update(kwargs)
        return expected_report
    monkeypatch.setattr(controller, "reverify_designs", fake_reverify)

    report = reverify_candidate_design(
        original, candidate, (proposal,),
        approved_expectation_case_ids=(proposal.case.case_id,),
    )

    assert report is expected_report
    assert observed["original_sources"] == original
    assert observed["proposed_sources"] == candidate
    assert observed["cases"][0].expected.origin is ExpectationOrigin.USER_APPROVED
    assert proposal.case.expected.origin is ExpectationOrigin.AI_PROPOSED


def test_candidate_reverification_keeps_ai_expectations_unapproved_without_explicit_approval(monkeypatch):
    proposal = generated_proposal()
    captured = {}

    def fake_reverify(**kwargs):
        captured.update(kwargs)
        return ReverificationReport(
            VerificationRun(kwargs["original_sources"], ()),
            VerificationRun(kwargs["proposed_sources"], ()),
            (),
        )

    monkeypatch.setattr(controller, "reverify_designs", fake_reverify)
    original = (SourceFile("dut.v", "module dut; endmodule"),)
    candidate = (SourceFile("dut.v", "module dut; // candidate\nendmodule"),)

    reverify_candidate_design(original, candidate, (proposal,))

    assert captured["cases"][0].expected.origin is ExpectationOrigin.AI_PROPOSED
    assert not captured["cases"][0].expected.approved
    assert proposal.case.expected.origin is ExpectationOrigin.AI_PROPOSED


@pytest.mark.parametrize("operation", ["execute", "reverify"])
def test_verification_orchestration_reports_backend_exceptions_as_verification_failures(monkeypatch, operation):
    proposal = generated_proposal()
    design = (SourceFile("dut.v", "module dut; endmodule"),)
    candidates = (proposal,)
    function = execute_test_proposals
    target = "run_verification"
    if operation == "reverify":
        function = reverify_candidate_design
        target = "reverify_designs"

    def invoke():
        if operation == "reverify":
            return function(design, design, candidates)
        return function(design, candidates)

    monkeypatch.setattr(controller, target, lambda *args, **kw: (_ for _ in ()).throw(RuntimeError("sensitive backend detail")))
    with pytest.raises(AIControllerError) as runner_error:
        invoke()
    assert runner_error.value.category == "verification_failure"
    assert "sensitive backend detail" not in str(runner_error.value)

    monkeypatch.setattr(controller, target, lambda *args, **kw: (_ for _ in ()).throw(ValueError("internal backend detail")))
    with pytest.raises(AIControllerError) as value_error:
        invoke()
    assert value_error.value.category == "verification_failure"
    assert "internal backend detail" not in str(value_error.value)



@pytest.mark.parametrize(
    "sources",
    [
        (object(),),
        (SourceFile("", "module dut; endmodule"),),
        (SourceFile("dut.v", "  "),),
        (SourceFile("dut.v", "module dut; endmodule"), SourceFile("DUT.V", "module other; endmodule")),
    ],
    ids=("invalid-object", "empty-filename", "empty-content", "duplicate-filename"),
)
def test_explanation_rejects_invalid_or_duplicate_source_files(sources):
    with pytest.raises(AIControllerError) as raised:
        explain_diagnostics(sources, client=FakeClient(analysis_json()))

    assert raised.value.category == "invalid_input"


def test_execute_proposals_rejects_duplicate_selected_case_ids():
    proposal = generated_proposal()

    with pytest.raises(AIControllerError) as raised:
        execute_test_proposals(
            (SourceFile("dut.v", "module dut; endmodule"),),
            (proposal, proposal),
        )

    assert raised.value.category == "invalid_input"


@pytest.mark.parametrize(
    ("field", "claim"),
    [
        ("name", "The design passed all tests."),
        ("intended_behavior", "Verification succeeded for the design."),
        ("intended_behavior", "All tests are passing."),
        ("assumptions", "The tests are passing."),
        ("uncertainty", "All simulations are successful."),
        ("assumptions", "All checks are green."),
        ("uncertainty", "The module is verified."),
        ("testbench_source", "// The design compiled successfully\nmodule reset_tb; endmodule"),
        ("expected_lines", "All tests passed successfully."),
        ("expected_markers", "Verification passed."),
        ("case_id", "The design passed verification."),
        ("testbench_filename", "All tests passed.v"),
        ("top_module", "The design passed verification."),
    ],
)
def test_generation_rejects_unsupported_claims_in_visible_proposal_fields(field, claim):
    response = json.loads(proposal_json())
    if field in ("assumptions", "expected_lines", "expected_markers"):
        response[field] = [claim]
    else:
        response[field] = claim

    with pytest.raises(AIControllerError) as raised:
        generate_testbench_proposal(
            (SourceFile("dut.v", "module dut; endmodule"),),
            client=FakeClient(json.dumps(response)),
        )

    assert raised.value.category == "malformed_response"


def test_generation_allows_safe_negated_verification_wording():
    response = json.loads(proposal_json())
    response["intended_behavior"] = "The design is not verified until the testbench runs."
    response["uncertainty"] = "The module has not been verified against other reset timings."

    proposal = generate_testbench_proposal(
        (SourceFile("dut.v", "module dut; endmodule"),),
        client=FakeClient(json.dumps(response)),
    )

    assert proposal.intended_behavior == response["intended_behavior"]


def test_explanation_maps_diagnostic_report_construction_errors_safely(monkeypatch):
    def fail_report(_result):
        raise RuntimeError("private diagnostic internals")

    monkeypatch.setattr(controller, "analyze_compilation_result", fail_report)
    compilation = CompilationResult(CompilationStatus.FAILED, (), None, None, ("iverilog",), returncode=1)

    with pytest.raises(AIControllerError) as raised:
        explain_diagnostics(compilation_result=compilation, client=FakeClient(analysis_json()))

    assert raised.value.category == "diagnostic_failure"
    assert "private diagnostic internals" not in str(raised.value)


def test_candidate_reverification_rejects_duplicate_selected_case_ids():
    proposal = generated_proposal()
    sources = (SourceFile("dut.v", "module dut; endmodule"),)

    with pytest.raises(AIControllerError) as raised:
        reverify_candidate_design(sources, sources, (proposal, proposal))

    assert raised.value.category == "invalid_input"



def test_explanation_maps_simulation_diagnostic_construction_errors_safely(monkeypatch):
    def fail_report(_result, **_kwargs):
        raise RuntimeError("private simulation diagnostic internals")

    monkeypatch.setattr(controller, "analyze_simulation_result", fail_report)
    simulation = SimulationResult(
        SimulationStatus.FAILED,
        Path("run.vvp"),
        ("vvp", "run.vvp"),
        returncode=1,
    )
    case = VerificationCase(
        "simulation-case",
        "Simulation case",
        (SourceFile("tb.v", "module tb; endmodule"),),
        "tb",
    )
    result = CaseResult(case, CaseOutcome.SIMULATION_FAILED, simulation=simulation)

    with pytest.raises(AIControllerError) as raised:
        explain_diagnostics(case_result=result, client=FakeClient(analysis_json()))

    assert raised.value.category == "diagnostic_failure"
    assert "private simulation diagnostic internals" not in str(raised.value)
