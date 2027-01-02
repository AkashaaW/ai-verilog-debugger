"""Streamlit application navigation regression tests."""

from pathlib import Path

import pytest
from streamlit.testing.v1 import AppTest

from verilog_debugger.ai import (
    AIAnalysis,
    Confidence,
    CorrectionSuggestion,
    EvidenceReference,
    GeneratedTestProposal,
    IdentifiedIssue,
)
from verilog_debugger.engines.compilation import CompilationResult, CompilationStatus
from verilog_debugger.engines.simulation import SimulationResult, SimulationStatus
from verilog_debugger.ui import controller
from verilog_debugger.ui.controller import AIControllerError
from verilog_debugger.ui.streamlit_app import (
    _candidate_reverification_stale_categories,
    _comparison_summary_counts,
)
from verilog_debugger.verification.models import (
    CaseOrigin,
    CaseOutcome,
    CaseComparison,
    CaseResult,
    ComparisonKind,
    ExpectationOrigin,
    ExpectedOutcome,
    SourceFile,
    ReverificationReport,
    VerificationCase,
    VerificationRun,
)


APP_PATH = Path(__file__).parents[1] / "src" / "verilog_debugger" / "ui" / "streamlit_app.py"


def test_run_results_navigation_renders_results_instead_of_ai_placeholder():
    app = AppTest.from_file(str(APP_PATH), default_timeout=15).run()
    navigation = next(widget for widget in app.radio if widget.label == "Project navigation")
    run_results_option = next(option for option in navigation.options if option.endswith("Run Results"))

    navigation.set_value(run_results_option)
    app.run()

    assert not app.exception
    rendered_markdown = [element.value for element in app.markdown]
    assert any("Nothing has run yet" in value for value in rendered_markdown)
    assert not any("Gemini assistance will appear here" in value for value in rendered_markdown)



def _open_ai_page(app):
    navigation = next(widget for widget in app.radio if widget.label == "Project navigation")
    ai_option = next(option for option in navigation.options if option.endswith("AI Assistant"))
    navigation.set_value(ai_option)
    return app.run()


def _sample_analysis():
    return AIAnalysis(
        summary="The supplied compiler evidence identifies a syntax issue.",
        issues=(IdentifiedIssue(
            title="Syntax issue",
            explanation="Icarus reported a syntax error in the supplied source evidence.",
            likely_causes=("A statement may be incomplete.",),
            evidence_references=(EvidenceReference("C1", "syntax error"),),
            suggested_corrections=(CorrectionSuggestion(
                "counter.v:4", "Review the statement syntax.", "The compiler reported this location."
            ),),
        ),),
        confidence=Confidence.MEDIUM,
        uncertainty="The complete module context may be needed.",
    )


def _failed_compilation():
    return CompilationResult(
        CompilationStatus.FAILED,
        (),
        None,
        None,
        ("iverilog",),
        returncode=1,
        stderr="syntax error",
    )


def _sample_proposal(case_id="counter-test", *, expected=True, name="Counter reset test"):
    expected_outcome = (
        ExpectedOutcome(ExpectationOrigin.AI_PROPOSED, lines=("RESET_OK",))
        if expected else None
    )
    case = VerificationCase(
        case_id,
        name,
        (SourceFile("tb_counter.v", "module tb_counter; initial $finish; endmodule"),),
        "tb_counter",
        origin=CaseOrigin.AI_PROPOSED,
        expected=expected_outcome,
    )
    return GeneratedTestProposal(
        case,
        "Check reset behavior.",
        ("Reset is active high.",),
        "Reset timing is inferred from the supplied context.",
    )


def _set_current_compilation(app, sources, result, *, top_module="", timeout=30.0):
    app.session_state["design_sources"] = sources
    app.session_state["design_top_module"] = top_module
    app.session_state["compile_timeout"] = timeout
    app.session_state["ui_compilation_result"] = result
    app.session_state["ui_compilation_snapshot"] = (sources, top_module, timeout)


def _set_current_verification(
    app, design_sources, testbench_sources, result, *, top_module="tb", timeout=30.0
):
    app.session_state["design_sources"] = design_sources
    app.session_state["testbench_sources"] = testbench_sources
    app.session_state["testbench_top_module"] = top_module
    app.session_state["verification_timeout"] = timeout
    app.session_state["verification_use_expectations"] = False
    app.session_state["verification_expected_lines"] = ""
    app.session_state["verification_expected_markers"] = ""
    app.session_state["ui_case_result"] = result
    app.session_state["ui_verification_snapshot"] = (
        design_sources, testbench_sources, top_module, timeout, (), ()
    )


def test_ai_assistant_page_renders_mocked_advisory_explanation_once(monkeypatch):
    sources = (SourceFile("counter.v", "module counter; endmodule"),)
    compilation = _failed_compilation()
    simulation = SimulationResult(
        SimulationStatus.FAILED,
        Path("run.vvp"),
        ("vvp", "run.vvp"),
        returncode=1,
        stderr="assertion failed",
    )
    case = VerificationCase("counter-case", "Counter test", (SourceFile("tb.v", "module tb; endmodule"),), "tb")
    case_result = CaseResult(case, CaseOutcome.SIMULATION_FAILED, compilation, simulation)
    analysis = _sample_analysis()
    calls = []

    def explain(supplied_sources, *, compilation_result, case_result):
        calls.append((supplied_sources, compilation_result, case_result))
        return analysis

    monkeypatch.setattr(controller, "explain_diagnostics", explain)
    app = AppTest.from_file(str(APP_PATH), default_timeout=15).run()
    _set_current_compilation(app, sources, compilation)
    _set_current_verification(app, sources, case.testbench_sources, case_result)
    _open_ai_page(app)

    next(button for button in app.button if button.key == "ai_explain_diagnostics").click()
    app.run()

    assert not app.exception
    assert calls == [(sources, compilation, case_result)]
    rendered = "\n".join(element.value for element in app.markdown)
    captions = "\n".join(element.value for element in app.caption)
    assert "The supplied compiler evidence identifies a syntax issue." in rendered
    assert any(item.label == "Syntax issue" for item in app.expander)
    assert "A statement may be incomplete." in rendered
    assert "Evidence C1: syntax error" in captions
    assert "Review the statement syntax." in rendered
    assert "Confidence: medium" in captions
    assert any("AI explanation only" in element.value for element in app.info)

    app.run()
    assert len(calls) == 1
    assert not app.exception


def test_ai_explanation_action_is_unavailable_without_diagnostic_results():
    app = AppTest.from_file(str(APP_PATH), default_timeout=15).run()
    app.session_state["design_sources"] = (SourceFile("counter.v", "module counter; endmodule"),)
    _open_ai_page(app)

    button = next(item for item in app.button if item.key == "ai_explain_diagnostics")
    rendered = "\n".join(element.value for element in app.markdown)
    assert button.disabled
    assert "No compiler or simulation evidence yet" in rendered
    assert not app.exception


def test_ai_explanation_rejects_compilation_evidence_after_design_sources_are_removed(monkeypatch):
    compilation = _failed_compilation()
    old_sources = (SourceFile("counter.v", "module counter; endmodule"),)
    calls = []

    def explain(*_args, **_kwargs):
        calls.append(True)
        return _sample_analysis()

    monkeypatch.setattr(controller, "explain_diagnostics", explain)
    app = AppTest.from_file(str(APP_PATH), default_timeout=15).run()
    app.session_state["design_sources"] = ()
    app.session_state["ui_compilation_result"] = compilation
    app.session_state["ui_compilation_snapshot"] = (old_sources, "", 30.0)
    _open_ai_page(app)

    button = next(item for item in app.button if item.key == "ai_explain_diagnostics")
    rendered = "\n".join(item.value for item in app.markdown)
    alerts = "\n".join(item.value for item in app.warning)
    assert button.disabled
    assert calls == []
    assert "earlier workspace inputs or configuration" in alerts
    assert "Rerun Compile design or Run verification first" in alerts
    assert "The supplied compiler evidence identifies a syntax issue." not in rendered
    assert not app.exception


def test_ai_explanation_displays_safe_controller_errors(monkeypatch):
    compilation = _failed_compilation()

    def explain(*_args, **_kwargs):
        raise AIControllerError(
            "missing_credentials",
            "Gemini is not configured. Set GEMINI_API_KEY in the application environment.",
        )

    monkeypatch.setattr(controller, "explain_diagnostics", explain)
    app = AppTest.from_file(str(APP_PATH), default_timeout=15).run()
    sources = (SourceFile("counter.v", "module counter; endmodule"),)
    _set_current_compilation(app, sources, compilation)
    _open_ai_page(app)

    next(button for button in app.button if button.key == "ai_explain_diagnostics").click()
    app.run()

    assert not app.exception
    assert any("Missing Credentials" in item.value for item in app.error)
    assert any("GEMINI_API_KEY" in item.value for item in app.error)



def test_changed_design_source_disables_explanation_for_old_compile_result(monkeypatch):
    old_sources = (SourceFile("counter.v", "module counter; endmodule"),)
    current_sources = (SourceFile("counter.v", "module counter; reg q; endmodule"),)
    calls = []
    monkeypatch.setattr(controller, "explain_diagnostics", lambda *args, **kwargs: calls.append((args, kwargs)))
    app = AppTest.from_file(str(APP_PATH), default_timeout=15).run()
    app.session_state["design_sources"] = current_sources
    app.session_state["ui_compilation_result"] = _failed_compilation()
    app.session_state["ui_compilation_snapshot"] = (old_sources, "", 30.0)
    _open_ai_page(app)

    button = next(item for item in app.button if item.key == "ai_explain_diagnostics")
    assert button.disabled
    assert calls == []
    assert any("earlier workspace inputs or configuration" in item.value for item in app.warning)
    assert not app.exception


def test_changed_testbench_disables_explanation_for_old_verification_result(monkeypatch):
    design = (SourceFile("counter.v", "module counter; endmodule"),)
    old_testbench = (SourceFile("tb.v", "module tb; initial $finish; endmodule"),)
    current_testbench = (SourceFile("tb.v", "module tb; initial #1 $finish; endmodule"),)
    old_case = VerificationCase("old-case", "Old test", old_testbench, "tb")
    old_result = CaseResult(old_case, CaseOutcome.SIMULATION_FAILED)
    calls = []
    monkeypatch.setattr(controller, "explain_diagnostics", lambda *args, **kwargs: calls.append((args, kwargs)))
    app = AppTest.from_file(str(APP_PATH), default_timeout=15).run()
    app.session_state["design_sources"] = design
    app.session_state["testbench_sources"] = current_testbench
    app.session_state["ui_case_result"] = old_result
    app.session_state["ui_verification_snapshot"] = (design, old_testbench, "tb", 30.0, (), ())
    _open_ai_page(app)

    button = next(item for item in app.button if item.key == "ai_explain_diagnostics")
    assert button.disabled
    assert calls == []
    assert any("verification/simulation evidence" in item.value for item in app.warning)
    assert not app.exception


def test_current_compilation_remains_usable_when_verification_is_stale(monkeypatch):
    design = (SourceFile("counter.v", "module counter; endmodule"),)
    old_testbench = (SourceFile("tb.v", "module tb; initial $finish; endmodule"),)
    current_testbench = (SourceFile("tb.v", "module tb; initial #1 $finish; endmodule"),)
    compilation = _failed_compilation()
    old_case = VerificationCase("counter-case", "Counter test", old_testbench, "tb")
    old_result = CaseResult(old_case, CaseOutcome.SIMULATION_FAILED)
    calls = []

    def explain(sources, *, compilation_result, case_result):
        calls.append((sources, compilation_result, case_result))
        return _sample_analysis()

    monkeypatch.setattr(controller, "explain_diagnostics", explain)
    app = AppTest.from_file(str(APP_PATH), default_timeout=15).run()
    _set_current_compilation(app, design, compilation)
    _set_current_verification(app, design, old_testbench, old_result)
    app.session_state["testbench_sources"] = current_testbench
    _open_ai_page(app)

    button = next(item for item in app.button if item.key == "ai_explain_diagnostics")
    assert not button.disabled
    assert any("verification/simulation evidence" in item.value for item in app.warning)
    button.click()
    app.run()

    assert calls == [(design, compilation, None)]
    assert not app.exception


def test_current_verification_remains_usable_when_compilation_is_stale(monkeypatch):
    old_design = (SourceFile("counter.v", "module counter; endmodule"),)
    current_design = (SourceFile("counter.v", "module counter; reg q; endmodule"),)
    testbench = (SourceFile("tb.v", "module tb; initial $finish; endmodule"),)
    compilation = _failed_compilation()
    case = VerificationCase("counter-case", "Counter test", testbench, "tb")
    current_result = CaseResult(case, CaseOutcome.SIMULATION_FAILED, compilation=compilation)
    calls = []

    def explain(sources, *, compilation_result, case_result):
        calls.append((sources, compilation_result, case_result))
        return _sample_analysis()

    monkeypatch.setattr(controller, "explain_diagnostics", explain)
    app = AppTest.from_file(str(APP_PATH), default_timeout=15).run()
    _set_current_compilation(app, old_design, compilation)
    _set_current_verification(app, current_design, testbench, current_result)
    _open_ai_page(app)

    button = next(item for item in app.button if item.key == "ai_explain_diagnostics")
    assert not button.disabled
    assert any("compilation evidence" in item.value for item in app.warning)
    button.click()
    app.run()

    assert calls == [(current_design, None, current_result)]
    assert not app.exception


def test_changed_compile_configuration_disables_explanation_for_old_result():
    sources = (SourceFile("counter.v", "module counter; endmodule"),)
    app = AppTest.from_file(str(APP_PATH), default_timeout=15).run()
    app.session_state["design_sources"] = sources
    app.session_state["compile_timeout"] = 60.0
    app.session_state["ui_compilation_result"] = _failed_compilation()
    app.session_state["ui_compilation_snapshot"] = (sources, "", 30.0)
    _open_ai_page(app)

    button = next(item for item in app.button if item.key == "ai_explain_diagnostics")
    assert button.disabled
    assert any("earlier workspace inputs or configuration" in item.value for item in app.warning)
    assert not app.exception


def test_changed_verification_configuration_disables_explanation_for_old_result():
    design = (SourceFile("counter.v", "module counter; endmodule"),)
    testbench = (SourceFile("tb.v", "module tb; initial $finish; endmodule"),)
    case = VerificationCase("counter-case", "Counter test", testbench, "tb")
    result = CaseResult(case, CaseOutcome.SIMULATION_FAILED)
    app = AppTest.from_file(str(APP_PATH), default_timeout=15).run()
    _set_current_verification(app, design, testbench, result, timeout=30.0)
    app.session_state["verification_timeout"] = 60.0
    _open_ai_page(app)

    button = next(item for item in app.button if item.key == "ai_explain_diagnostics")
    assert button.disabled
    assert any("earlier workspace inputs or configuration" in item.value for item in app.warning)
    assert not app.exception


def test_changing_compilation_result_invalidates_cached_explanation(monkeypatch):
    sources = (SourceFile("counter.v", "module counter; endmodule"),)
    first_result = _failed_compilation()
    second_result = CompilationResult(
        CompilationStatus.FAILED, (), None, None, ("iverilog",), returncode=1, stderr="different syntax error"
    )
    calls = []

    def explain(*_args, **_kwargs):
        calls.append(True)
        return _sample_analysis()

    monkeypatch.setattr(controller, "explain_diagnostics", explain)
    app = AppTest.from_file(str(APP_PATH), default_timeout=15).run()
    _set_current_compilation(app, sources, first_result)
    _open_ai_page(app)
    next(item for item in app.button if item.key == "ai_explain_diagnostics").click()
    app.run()
    assert app.session_state["ui_ai_analysis"] is not None

    app.session_state["ui_compilation_result"] = second_result
    app.run()

    assert app.session_state["ui_ai_analysis"] is None
    assert app.session_state["ui_ai_explanation_error"] is None
    assert len(calls) == 1
    assert not app.exception


def test_replacing_case_result_invalidates_cached_explanation(monkeypatch):
    design = (SourceFile("counter.v", "module counter; endmodule"),)
    testbench = (SourceFile("tb.v", "module tb; initial $finish; endmodule"),)
    case = VerificationCase("counter-case", "Counter test", testbench, "tb")
    first_result = CaseResult(case, CaseOutcome.SIMULATION_FAILED, compilation=_failed_compilation())
    replacement_result = CaseResult(
        case,
        CaseOutcome.SIMULATION_FAILED,
        compilation=CompilationResult(
            CompilationStatus.FAILED, (), None, None, ("iverilog",), returncode=1, stderr="replacement evidence"
        ),
        errors=("A different verification execution was recorded.",),
    )
    calls = []

    def explain(*_args, **_kwargs):
        calls.append(True)
        return _sample_analysis()

    monkeypatch.setattr(controller, "explain_diagnostics", explain)
    app = AppTest.from_file(str(APP_PATH), default_timeout=15).run()
    _set_current_verification(app, design, testbench, first_result)
    _open_ai_page(app)
    next(item for item in app.button if item.key == "ai_explain_diagnostics").click()
    app.run()
    assert app.session_state["ui_ai_analysis"] is not None

    app.session_state["ui_case_result"] = replacement_result
    app.run()

    assert app.session_state["ui_ai_analysis"] is None
    assert app.session_state["ui_ai_explanation_error"] is None
    assert len(calls) == 1
    assert not app.exception


def test_rerunning_compile_refreshes_snapshot_and_reenables_explanation(monkeypatch):
    sources = (SourceFile("counter.v", "module counter; endmodule"),)
    monkeypatch.setattr(controller, "compile_uploaded_sources", lambda *_args, **_kwargs: _failed_compilation())
    app = AppTest.from_file(str(APP_PATH), default_timeout=15).run()
    next(item for item in app.file_uploader if item.key.startswith("design_sources_uploader_")).set_value(
        ("counter.v", sources[0].content.encode(), "text/plain")
    )
    app.run()
    compile_button = next(item for item in app.button if item.key == "workspace_compile")
    assert not compile_button.disabled
    compile_button.click()
    app.run()

    assert app.session_state["ui_compilation_snapshot"] == (sources, "", 30.0)
    _open_ai_page(app)
    explanation_button = next(item for item in app.button if item.key == "ai_explain_diagnostics")
    assert not explanation_button.disabled
    assert not app.exception


def test_workspace_configuration_persists_for_snapshot_checks_after_navigation():
    sources = (SourceFile("counter.v", "module counter; endmodule"),)
    app = AppTest.from_file(str(APP_PATH), default_timeout=15).run()
    _set_current_compilation(app, sources, _failed_compilation(), timeout=30.0)

    next(item for item in app.number_input if item.key == "ui_compile_timeout_input").set_value(60.0)
    app.run()
    assert app.session_state["compile_timeout"] == 60.0

    _open_ai_page(app)

    button = next(item for item in app.button if item.key == "ai_explain_diagnostics")
    assert button.disabled
    assert app.session_state["compile_timeout"] == 60.0
    assert any("compilation evidence" in item.value for item in app.warning)
    assert not app.exception


def test_proposal_generation_and_execution_require_explicit_button_clicks(monkeypatch):
    calls = {"generate": 0, "execute": 0}

    def generate(*_args, **_kwargs):
        calls["generate"] += 1
        return _sample_proposal()

    def execute(*_args, **_kwargs):
        calls["execute"] += 1
        return VerificationRun((), ())

    monkeypatch.setattr(controller, "generate_testbench_proposal", generate)
    monkeypatch.setattr(controller, "execute_test_proposals", execute)
    app = AppTest.from_file(str(APP_PATH), default_timeout=15).run()
    app.session_state["design_sources"] = (SourceFile("counter.v", "module counter; endmodule"),)
    _open_ai_page(app)
    app.run()
    app.run()

    assert calls == {"generate": 0, "execute": 0}
    assert app.session_state["ui_ai_test_proposals"] == ()
    assert not app.exception


def test_multiple_proposals_persist_across_reruns_and_render_review_content(monkeypatch):
    proposals = iter((_sample_proposal("counter-reset"), _sample_proposal("counter-rollover", name="Rollover test")))
    calls = []

    def generate(sources, *, design_context):
        calls.append((sources, design_context))
        return next(proposals)

    monkeypatch.setattr(controller, "generate_testbench_proposal", generate)
    app = AppTest.from_file(str(APP_PATH), default_timeout=15).run()
    sources = (SourceFile("counter.v", "module counter; endmodule"),)
    app.session_state["design_sources"] = sources
    _open_ai_page(app)

    next(item for item in app.button if item.key == "ui_ai_test_generate").click()
    app.run()
    assert len(app.session_state["ui_ai_test_proposals"]) == 1
    app.run()
    next(item for item in app.button if item.key == "ui_ai_test_generate").click()
    app.run()

    assert len(app.session_state["ui_ai_test_proposals"]) == 2
    assert len(app.session_state["ui_ai_test_proposal_snapshots"]) == 2
    assert len(calls) == 2
    rendered = "\n".join(item.value for item in app.markdown)
    assert "AI-proposed · Not executed or verified" in "\n".join(item.value for item in app.caption)
    assert "Intended behavior" in rendered
    assert "Assumptions" in rendered
    assert "Uncertainty" in rendered
    assert "tb_counter" in rendered
    assert "tb_counter.v" in rendered
    assert "RESET_OK" in "\n".join(item.value for item in app.code)
    assert "workspace testbench/support uploads are not included" in "\n".join(item.value for item in app.caption)
    assert not app.exception


def test_duplicate_current_proposal_ids_are_not_executable(monkeypatch):
    calls = {"generate": 0, "execute": 0}

    def generate(*_args, **_kwargs):
        calls["generate"] += 1
        return _sample_proposal("duplicate-id")

    def execute(*_args, **_kwargs):
        calls["execute"] += 1
        return VerificationRun((), ())

    monkeypatch.setattr(controller, "generate_testbench_proposal", generate)
    monkeypatch.setattr(controller, "execute_test_proposals", execute)
    app = AppTest.from_file(str(APP_PATH), default_timeout=15).run()
    app.session_state["design_sources"] = (SourceFile("counter.v", "module counter; endmodule"),)
    _open_ai_page(app)
    for _ in range(2):
        next(item for item in app.button if item.key == "ui_ai_test_generate").click()
        app.run()

    selectors = [item for item in app.checkbox if item.key.startswith("ui_ai_test_selected_")]
    assert len(selectors) == 2 and all(item.disabled for item in selectors)
    assert next(item for item in app.button if item.key == "ui_ai_test_execute").disabled
    assert any("share a case ID" in item.value for item in app.warning)
    assert calls == {"generate": 2, "execute": 0}
    assert not app.exception


@pytest.mark.parametrize(
    ("decision", "expected_approved_ids"),
    [
        ("Leave unapproved", ()),
        ("Approve for verification", ("counter-test",)),
        ("Reject proposed expectations", ()),
    ],
)
def test_selection_and_expectation_decision_are_separate(monkeypatch, decision, expected_approved_ids):
    proposal = _sample_proposal()
    captured = []
    monkeypatch.setattr(controller, "generate_testbench_proposal", lambda *_args, **_kwargs: proposal)

    def execute(design_sources, selected_proposals, *, approved_expectation_case_ids):
        captured.append((design_sources, selected_proposals, approved_expectation_case_ids))
        return VerificationRun(design_sources, ())

    monkeypatch.setattr(controller, "execute_test_proposals", execute)
    app = AppTest.from_file(str(APP_PATH), default_timeout=15).run()
    sources = (SourceFile("counter.v", "module counter; endmodule"),)
    app.session_state["design_sources"] = sources
    _open_ai_page(app)
    next(item for item in app.button if item.key == "ui_ai_test_generate").click()
    app.run()

    next(item for item in app.checkbox if item.key == "ui_ai_test_selected_0").set_value(True)
    next(item for item in app.radio if item.key == "ui_ai_test_expectation_decision_0").set_value(decision)
    app.run()
    assert not next(item for item in app.button if item.key == "ui_ai_test_execute").disabled
    next(item for item in app.button if item.key == "ui_ai_test_execute").click()
    app.run()

    assert len(captured) == 1
    assert captured[0][0] == sources
    assert captured[0][1] == (proposal,)
    assert captured[0][2] == expected_approved_ids
    assert "Only ‘Approve for verification’" in "\n".join(item.value for item in app.caption)
    assert not app.exception


def test_proposal_without_expected_outputs_has_no_approval_control(monkeypatch):
    proposal = _sample_proposal(expected=False)
    captured = []
    monkeypatch.setattr(controller, "generate_testbench_proposal", lambda *_args, **_kwargs: proposal)
    monkeypatch.setattr(
        controller,
        "execute_test_proposals",
        lambda design, selected, *, approved_expectation_case_ids: captured.append(
            approved_expectation_case_ids
        ) or VerificationRun(design, ()),
    )
    app = AppTest.from_file(str(APP_PATH), default_timeout=15).run()
    app.session_state["design_sources"] = (SourceFile("counter.v", "module counter; endmodule"),)
    _open_ai_page(app)
    next(item for item in app.button if item.key == "ui_ai_test_generate").click()
    app.run()

    assert not any(item.key == "ui_ai_test_expectation_decision_0" for item in app.radio)
    assert any("No expected output was proposed" in item.value for item in app.caption)
    next(item for item in app.checkbox if item.key == "ui_ai_test_selected_0").set_value(True)
    app.run()
    next(item for item in app.button if item.key == "ui_ai_test_execute").click()
    app.run()

    assert captured == [()]
    assert not app.exception


@pytest.mark.parametrize("stale_input", ["design", "context"])
def test_stale_proposal_cannot_be_selected_or_executed(monkeypatch, stale_input):
    proposal = _sample_proposal()
    execute_calls = []
    monkeypatch.setattr(controller, "generate_testbench_proposal", lambda *_args, **_kwargs: proposal)
    monkeypatch.setattr(controller, "execute_test_proposals", lambda *args, **kwargs: execute_calls.append(True))
    app = AppTest.from_file(str(APP_PATH), default_timeout=15).run()
    app.session_state["design_sources"] = (SourceFile("counter.v", "module counter; endmodule"),)
    _open_ai_page(app)
    next(item for item in app.button if item.key == "ui_ai_test_generate").click()
    app.run()

    if stale_input == "design":
        app.session_state["design_sources"] = (SourceFile("counter.v", "module counter; reg q; endmodule"),)
        app.run()
    else:
        next(item for item in app.text_area if item.key == "ui_ai_test_context_input").set_value("Changed reset timing assumption.")
        app.run()

    assert next(item for item in app.checkbox if item.key == "ui_ai_test_selected_0").disabled
    assert next(item for item in app.button if item.key == "ui_ai_test_execute").disabled
    assert any("different design sources or context" in item.value for item in app.warning)
    assert execute_calls == []
    assert not app.exception


def test_execution_results_are_bound_to_selected_proposals_and_decisions(monkeypatch):
    proposal = _sample_proposal(expected=False)
    run = VerificationRun(
        (SourceFile("counter.v", "module counter; endmodule"),),
        (CaseResult(proposal.case, CaseOutcome.COMPLETED_WITHOUT_EXPECTATIONS),),
    )
    execute_calls = []
    monkeypatch.setattr(controller, "generate_testbench_proposal", lambda *_args, **_kwargs: proposal)
    monkeypatch.setattr(
        controller,
        "execute_test_proposals",
        lambda *args, **kwargs: execute_calls.append((args, kwargs)) or run,
    )
    app = AppTest.from_file(str(APP_PATH), default_timeout=15).run()
    app.session_state["design_sources"] = run.design_sources
    _open_ai_page(app)
    next(item for item in app.button if item.key == "ui_ai_test_generate").click()
    app.run()
    next(item for item in app.checkbox if item.key == "ui_ai_test_selected_0").set_value(True)
    app.run()
    next(item for item in app.button if item.key == "ui_ai_test_execute").click()
    app.run()

    assert len(execute_calls) == 1
    assert any(item.label == "Counter reset test: completed_without_expectations" for item in app.expander)
    assert any("compiler, simulator, and explicitly approved expectations" in item.value for item in app.info)

    next(item for item in app.checkbox if item.key == "ui_ai_test_selected_0").set_value(False)
    app.run()
    assert any("earlier design, proposal selection, or expectation decision" in item.value for item in app.warning)
    assert not any(item.label == "Counter reset test: completed_without_expectations" for item in app.expander)
    assert len(execute_calls) == 1
    assert not app.exception


def test_proposal_errors_are_shown_safely(monkeypatch):
    def fail_generation(*_args, **_kwargs):
        raise AIControllerError("missing_credentials", "Gemini is not configured. Set GEMINI_API_KEY in the application environment.")

    monkeypatch.setattr(controller, "generate_testbench_proposal", fail_generation)
    app = AppTest.from_file(str(APP_PATH), default_timeout=15).run()
    app.session_state["design_sources"] = (SourceFile("counter.v", "module counter; endmodule"),)
    _open_ai_page(app)
    next(item for item in app.button if item.key == "ui_ai_test_generate").click()
    app.run()
    assert any("Missing Credentials" in item.value for item in app.error)
    assert any("GEMINI_API_KEY" in item.value for item in app.error)
    assert not app.exception

    proposal = _sample_proposal(expected=False)
    monkeypatch.setattr(controller, "generate_testbench_proposal", lambda *_args, **_kwargs: proposal)
    monkeypatch.setattr(
        controller,
        "execute_test_proposals",
        lambda *_args, **_kwargs: (_ for _ in ()).throw(
            AIControllerError("verification_failure", "The verification workflow could not complete. Review tool availability and try again.")
        ),
    )
    next(item for item in app.button if item.key == "ui_ai_test_generate").click()
    app.run()
    next(item for item in app.checkbox if item.key == "ui_ai_test_selected_0").set_value(True)
    app.run()
    next(item for item in app.button if item.key == "ui_ai_test_execute").click()
    app.run()
    assert any("Verification Failure" in item.value for item in app.error)
    assert not app.exception


def test_proposal_actions_do_not_invalidate_diagnostic_explanation_state(monkeypatch):
    proposal = _sample_proposal()
    analysis = _sample_analysis()
    monkeypatch.setattr(controller, "explain_diagnostics", lambda *_args, **_kwargs: analysis)
    monkeypatch.setattr(controller, "generate_testbench_proposal", lambda *_args, **_kwargs: proposal)
    app = AppTest.from_file(str(APP_PATH), default_timeout=15).run()
    sources = (SourceFile("counter.v", "module counter; endmodule"),)
    _set_current_compilation(app, sources, _failed_compilation())
    _open_ai_page(app)
    next(item for item in app.button if item.key == "ai_explain_diagnostics").click()
    app.run()
    cached_analysis = app.session_state["ui_ai_analysis"]
    cached_snapshot = app.session_state["ui_ai_explanation_snapshot"]

    next(item for item in app.button if item.key == "ui_ai_test_generate").click()
    app.run()

    assert app.session_state["ui_ai_analysis"] is cached_analysis
    assert app.session_state["ui_ai_explanation_snapshot"] == cached_snapshot
    assert not app.exception


def test_changing_expectation_decision_marks_previous_proposal_run_stale(monkeypatch):
    proposal = _sample_proposal()
    design = (SourceFile("counter.v", "module counter; endmodule"),)
    run = VerificationRun(
        design,
        (CaseResult(proposal.case, CaseOutcome.EXPECTATIONS_SATISFIED),),
    )
    execute_calls = []
    monkeypatch.setattr(controller, "generate_testbench_proposal", lambda *_args, **_kwargs: proposal)
    monkeypatch.setattr(
        controller,
        "execute_test_proposals",
        lambda *args, **kwargs: execute_calls.append((args, kwargs)) or run,
    )
    app = AppTest.from_file(str(APP_PATH), default_timeout=15).run()
    app.session_state["design_sources"] = design
    _open_ai_page(app)
    next(item for item in app.button if item.key == "ui_ai_test_generate").click()
    app.run()
    next(item for item in app.checkbox if item.key == "ui_ai_test_selected_0").set_value(True)
    next(item for item in app.radio if item.key == "ui_ai_test_expectation_decision_0").set_value(
        "Approve for verification"
    )
    app.run()
    next(item for item in app.button if item.key == "ui_ai_test_execute").click()
    app.run()

    assert len(execute_calls) == 1
    assert execute_calls[0][1]["approved_expectation_case_ids"] == (proposal.case.case_id,)
    assert any(item.label == "Counter reset test: expectations_satisfied" for item in app.expander)

    next(item for item in app.radio if item.key == "ui_ai_test_expectation_decision_0").set_value(
        "Reject proposed expectations"
    )
    app.run()

    assert any("earlier design, proposal selection, or expectation decision" in item.value for item in app.warning)
    assert not any(item.label == "Counter reset test: expectations_satisfied" for item in app.expander)
    assert len(execute_calls) == 1
    assert not app.exception


def test_design_change_marks_execution_stale_and_prevents_proposal_execution(monkeypatch):
    proposal = _sample_proposal(expected=False)
    old_design = (SourceFile("counter.v", "module counter; endmodule"),)
    changed_design = (SourceFile("counter.v", "module counter; reg q; endmodule"),)
    run = VerificationRun(
        old_design,
        (CaseResult(proposal.case, CaseOutcome.COMPLETED_WITHOUT_EXPECTATIONS),),
    )
    execute_calls = []
    monkeypatch.setattr(controller, "generate_testbench_proposal", lambda *_args, **_kwargs: proposal)
    monkeypatch.setattr(
        controller,
        "execute_test_proposals",
        lambda *args, **kwargs: execute_calls.append((args, kwargs)) or run,
    )
    app = AppTest.from_file(str(APP_PATH), default_timeout=15).run()
    app.session_state["design_sources"] = old_design
    _open_ai_page(app)
    next(item for item in app.button if item.key == "ui_ai_test_generate").click()
    app.run()
    next(item for item in app.checkbox if item.key == "ui_ai_test_selected_0").set_value(True)
    app.run()
    next(item for item in app.button if item.key == "ui_ai_test_execute").click()
    app.run()
    assert len(execute_calls) == 1

    app.session_state["design_sources"] = changed_design
    app.run()

    assert next(item for item in app.checkbox if item.key == "ui_ai_test_selected_0").disabled
    assert next(item for item in app.button if item.key == "ui_ai_test_execute").disabled
    assert any("different design sources or context" in item.value for item in app.warning)
    assert any("earlier design, proposal selection, or expectation decision" in item.value for item in app.warning)
    assert not any(item.label == "Counter reset test: completed_without_expectations" for item in app.expander)
    assert len(execute_calls) == 1
    assert not app.exception


def test_approval_is_isolated_between_proposals_across_reruns_and_navigation(monkeypatch):
    proposals = (_sample_proposal("counter-one"), _sample_proposal("counter-two", name="Second test"))
    generated = iter(proposals)
    execute_calls = []
    monkeypatch.setattr(controller, "generate_testbench_proposal", lambda *_args, **_kwargs: next(generated))
    monkeypatch.setattr(
        controller,
        "execute_test_proposals",
        lambda *args, **kwargs: execute_calls.append(kwargs["approved_expectation_case_ids"]) or VerificationRun(args[0], ()),
    )
    app = AppTest.from_file(str(APP_PATH), default_timeout=15).run()
    app.session_state["design_sources"] = (SourceFile("counter.v", "module counter; endmodule"),)
    _open_ai_page(app)
    for _ in range(2):
        next(item for item in app.button if item.key == "ui_ai_test_generate").click()
        app.run()

    next(item for item in app.radio if item.key == "ui_ai_test_expectation_decision_0").set_value(
        "Approve for verification"
    )
    app.run()
    assert next(item for item in app.radio if item.key == "ui_ai_test_expectation_decision_1").value == "Leave unapproved"
    next(item for item in app.checkbox if item.key == "ui_ai_test_selected_0").set_value(True)
    next(item for item in app.checkbox if item.key == "ui_ai_test_selected_1").set_value(True)
    app.run()
    next(item for item in app.button if item.key == "ui_ai_test_execute").click()
    app.run()

    assert execute_calls == [("counter-one",)]
    navigation = next(widget for widget in app.radio if widget.label == "Project navigation")
    navigation.set_value(next(option for option in navigation.options if option.endswith("Workspace")))
    app.run()
    _open_ai_page(app)

    decisions = {
        item.key: item.value
        for item in app.radio
        if item.key in {"ui_ai_test_expectation_decision_0", "ui_ai_test_expectation_decision_1"}
    }
    assert decisions["ui_ai_test_expectation_decision_1"] == "Leave unapproved"
    assert decisions["ui_ai_test_expectation_decision_0"] == "Leave unapproved"
    assert len(app.session_state["ui_ai_test_proposals"]) == 2
    assert execute_calls == [("counter-one",)]
    assert not app.exception


def test_generation_error_is_cleared_when_its_input_snapshot_changes(monkeypatch):
    def fail_generation(*_args, **_kwargs):
        raise AIControllerError("missing_credentials", "Gemini is not configured. Set GEMINI_API_KEY in the application environment.")

    monkeypatch.setattr(controller, "generate_testbench_proposal", fail_generation)
    app = AppTest.from_file(str(APP_PATH), default_timeout=15).run()
    app.session_state["design_sources"] = (SourceFile("counter.v", "module counter; endmodule"),)
    _open_ai_page(app)
    next(item for item in app.button if item.key == "ui_ai_test_generate").click()
    app.run()
    assert app.session_state["ui_ai_test_generation_error"] is not None

    next(item for item in app.text_area if item.key == "ui_ai_test_context_input").set_value(
        "Prioritize asynchronous reset behavior."
    )
    app.run()

    assert app.session_state["ui_ai_test_generation_error"] is None
    assert not any("Missing Credentials" in item.value for item in app.error)
    assert not app.exception


def _candidate_uploader(app):
    return next(item for item in app.file_uploader if item.key.startswith("ui_candidate_design_uploader_"))


def _upload_baseline_file(app, filename="original.v"):
    next(item for item in app.file_uploader if item.key.startswith("design_sources_uploader_")).set_value(
        (filename, b"module original; endmodule", "text/plain")
    )
    app.run()


def test_candidate_upload_is_validated_and_kept_separate_from_baseline():
    app = AppTest.from_file(str(APP_PATH), default_timeout=15).run()
    baseline = (SourceFile("original.v", "module original; endmodule"),)
    _upload_baseline_file(app)

    _candidate_uploader(app).set_value(
        ("candidate.sv", b"module candidate; endmodule", "text/plain")
    )
    app.run()

    assert app.session_state["candidate_design_sources"] == (
        SourceFile("candidate.sv", "module candidate; endmodule"),
    )
    assert app.session_state["design_sources"] == baseline
    visible_files = "\n".join(item.value for item in app.markdown)
    assert "Original workspace sources" in visible_files
    assert "Candidate design sources" in visible_files
    assert any("file-row" in item.value and "candidate.sv" in item.value for item in app.markdown)
    assert not app.exception


def test_invalid_candidate_upload_is_rejected_without_changing_baseline():
    app = AppTest.from_file(str(APP_PATH), default_timeout=15).run()
    baseline = (SourceFile("original.v", "module original; endmodule"),)
    _upload_baseline_file(app)

    _candidate_uploader(app).set_value(("candidate.v", b"", "text/plain"))
    app.run()

    assert app.session_state["candidate_design_sources"] == ()
    assert any("is empty" in item.value for item in app.error)
    assert app.session_state["design_sources"] == baseline
    assert not app.exception


def test_candidate_upload_rejects_case_insensitive_duplicate_filenames():
    app = AppTest.from_file(str(APP_PATH), default_timeout=15).run()

    _candidate_uploader(app).set_value(
        [
            ("candidate.v", b"module candidate; endmodule", "text/plain"),
            ("CANDIDATE.V", b"module candidate2; endmodule", "text/plain"),
        ]
    )
    app.run()

    assert app.session_state["candidate_design_sources"] == ()
    assert any("Duplicate upload filename" in item.value for item in app.error)
    assert not app.exception


def test_valid_candidate_replacement_replaces_previous_selection_without_touching_baseline():
    app = AppTest.from_file(str(APP_PATH), default_timeout=15).run()
    baseline = (SourceFile("original.v", "module original; endmodule"),)
    _upload_baseline_file(app)
    uploader = _candidate_uploader(app)
    uploader.set_value(("first.v", b"module first; endmodule", "text/plain"))
    app.run()

    _candidate_uploader(app).set_value(("replacement.sv", b"module replacement; endmodule", "text/plain"))
    app.run()

    assert app.session_state["candidate_design_sources"] == (
        SourceFile("replacement.sv", "module replacement; endmodule"),
    )
    assert app.session_state["design_sources"] == baseline
    assert not app.exception


def test_mixed_valid_and_invalid_candidate_upload_is_rejected_atomically():
    app = AppTest.from_file(str(APP_PATH), default_timeout=15).run()
    baseline = (SourceFile("original.v", "module original; endmodule"),)
    _upload_baseline_file(app)
    _candidate_uploader(app).set_value(
        [
            ("good.v", b"module good; endmodule", "text/plain"),
            ("bad.sv", b"\xff", "text/plain"),
        ]
    )
    app.run()

    assert app.session_state["candidate_design_sources"] == ()
    assert any("not valid UTF-8" in item.value for item in app.error)
    assert app.session_state["design_sources"] == baseline
    assert not app.exception


def test_compile_and_verification_actions_receive_only_baseline_sources(monkeypatch):
    app = AppTest.from_file(str(APP_PATH), default_timeout=15).run()
    baseline = (SourceFile("original.v", "module original; endmodule"),)
    _upload_baseline_file(app)
    _candidate_uploader(app).set_value(("candidate.v", b"module candidate; endmodule", "text/plain"))
    app.run()

    next(item for item in app.file_uploader if item.key.startswith("testbench_sources_uploader_")).set_value(
        ("tb.v", b"module tb; initial $finish; endmodule", "text/plain")
    )
    app.run()
    next(item for item in app.text_input if item.key == "ui_testbench_top_module_input").set_value("tb")
    app.run()

    compilation_inputs = []
    verification_inputs = []
    case = VerificationCase("uploaded", "Uploaded", (SourceFile("tb.v", "module tb; endmodule"),), "tb")
    monkeypatch.setattr(
        controller,
        "compile_uploaded_sources",
        lambda sources, **_kwargs: compilation_inputs.append(sources) or _failed_compilation(),
    )
    monkeypatch.setattr(
        controller,
        "verify_uploaded_sources",
        lambda design, _testbench, **_kwargs: verification_inputs.append(design)
        or CaseResult(case, CaseOutcome.COMPLETED_WITHOUT_EXPECTATIONS),
    )

    next(item for item in app.button if item.key == "workspace_compile").click()
    app.run()
    next(item for item in app.button if item.key == "workspace_verify").click()
    app.run()

    assert compilation_inputs == [baseline]
    assert verification_inputs == [baseline]
    assert app.session_state["candidate_design_sources"] == (
        SourceFile("candidate.v", "module candidate; endmodule"),
    )
    assert not app.exception


def test_candidate_sources_persist_across_reruns_and_explicit_clear():
    app = AppTest.from_file(str(APP_PATH), default_timeout=15).run()
    candidate = SourceFile("candidate.v", "module candidate; endmodule")
    _candidate_uploader(app).set_value((candidate.filename, candidate.content.encode(), "text/plain"))
    app.run()
    app.run()

    assert app.session_state["candidate_design_sources"] == (candidate,)

    _candidate_uploader(app).set_value(None)
    app.run()

    assert app.session_state["candidate_design_sources"] == ()
    assert not app.exception


def test_candidate_sources_persist_across_page_navigation():
    app = AppTest.from_file(str(APP_PATH), default_timeout=15).run()
    baseline = (SourceFile("original.v", "module original; endmodule"),)
    _upload_baseline_file(app)
    candidate = SourceFile("candidate.v", "module candidate; endmodule")
    _candidate_uploader(app).set_value((candidate.filename, candidate.content.encode(), "text/plain"))
    app.run()

    navigation = next(widget for widget in app.radio if widget.label == "Project navigation")
    navigation.set_value(next(option for option in navigation.options if option.endswith("AI Assistant")))
    app.run()
    assert app.session_state["candidate_design_sources"] == (candidate,)
    assert app.session_state["design_sources"] == baseline

    navigation = next(widget for widget in app.radio if widget.label == "Project navigation")
    navigation.set_value(next(option for option in navigation.options if option.endswith("Workspace")))
    app.run()

    assert app.session_state["candidate_design_sources"] == (candidate,)
    assert app.session_state["design_sources"] == baseline
    assert any("candidate.v" in item.value for item in app.markdown)
    assert not app.exception

    next(item for item in app.button if item.key == "ui_clear_baseline_sources").click()
    app.run()
    assert app.session_state["design_sources"] == ()
    assert app.session_state["candidate_design_sources"] == (candidate,)

    next(item for item in app.button if item.key == "ui_clear_candidate_sources").click()
    app.run()
    assert app.session_state["candidate_design_sources"] == ()
    assert any("No candidate files" in item.value for item in app.markdown)
    assert not app.exception


def _reverify_case(case_id="generated-case", *, expected=True):
    expected_outcome = (
        ExpectedOutcome(ExpectationOrigin.AI_PROPOSED, markers=("DONE",))
        if expected else None
    )
    return VerificationCase(
        case_id,
        f"Case {case_id}",
        (SourceFile(f"{case_id}.tb.v", "module tb; initial $finish; endmodule"),),
        "tb",
        origin=CaseOrigin.AI_PROPOSED,
        expected=expected_outcome,
    )


def _seed_reverification_proposals(app, cases, *, design=None, snapshots=None):
    design = design or (SourceFile("dut.v", "module dut; endmodule"),)
    cases = tuple(cases)
    app.session_state["design_sources"] = design
    app.session_state["candidate_design_sources"] = (
        SourceFile("dut.v", "module dut; wire candidate; endmodule"),
    )
    app.session_state["ui_ai_test_context"] = ""
    app.session_state["ui_ai_test_proposals"] = tuple(
        GeneratedTestProposal(case, "Check behavior.", (), "Timing may vary.")
        for case in cases
    )
    app.session_state["ui_ai_test_proposal_snapshots"] = snapshots or tuple(
        (design, "") for _ in cases
    )


def test_reverification_eligibility_includes_current_and_excludes_stale_proposals():
    app = AppTest.from_file(str(APP_PATH), default_timeout=15).run()
    design = (SourceFile("dut.v", "module dut; endmodule"),)
    current = _reverify_case("current")
    stale = _reverify_case("stale")
    _seed_reverification_proposals(
        app,
        (current, stale),
        design=design,
        snapshots=((design, ""), ((SourceFile("dut.v", "old"),), "")),
    )
    app.run()

    assert app.session_state["ui_candidate_reverify_eligible_case_ids"] == ("current",)
    assert app.session_state["ui_candidate_reverify_selected_case_ids"] == ()
    decisions = app.session_state["ui_candidate_reverify_expectation_approval_decisions"]
    assert decisions["current"]["approved"] is False
    assert "stale" not in decisions
    assert not app.exception


@pytest.mark.parametrize(
    ("outcome", "snapshot_matches", "eligible"),
    [
        (CaseOutcome.COMPLETED_WITHOUT_EXPECTATIONS, True, True),
        (CaseOutcome.COMPLETED_WITHOUT_EXPECTATIONS, False, False),
        (CaseOutcome.INVALID_CASE, True, False),
    ],
)
def test_reverification_eligibility_checks_latest_uploaded_testbench_case(
    outcome, snapshot_matches, eligible
):
    app = AppTest.from_file(str(APP_PATH), default_timeout=15).run()
    design = (SourceFile("dut.v", "module dut; endmodule"),)
    testbench = (SourceFile("tb.v", "module tb; initial $finish; endmodule"),)
    case = VerificationCase("uploaded-case", "Uploaded testbench", testbench, "tb")
    app.session_state["design_sources"] = design
    app.session_state["testbench_sources"] = testbench
    app.session_state["testbench_top_module"] = "tb"
    app.session_state["verification_timeout"] = 30.0
    app.session_state["verification_use_expectations"] = False
    app.session_state["ui_case_result"] = CaseResult(case, outcome)
    current_verification_snapshot = (design, testbench, "tb", 30.0, (), ())
    app.session_state["ui_verification_snapshot"] = (
        current_verification_snapshot if snapshot_matches else (design, (), "tb", 30.0, (), ())
    )
    app.session_state["ui_candidate_reverify_selected_case_ids"] = ("uploaded-case",)
    _open_ai_page(app)

    expected_ids = ("uploaded-case",) if eligible else ()
    assert app.session_state["ui_candidate_reverify_eligible_case_ids"] == expected_ids
    assert app.session_state["ui_candidate_reverify_selected_case_ids"] == expected_ids
    assert not app.exception


def test_reverification_eligibility_excludes_all_cases_with_duplicate_ids():
    app = AppTest.from_file(str(APP_PATH), default_timeout=15).run()
    design = (SourceFile("dut.v", "module dut; endmodule"),)
    proposal_case = _reverify_case("same-id")
    _seed_reverification_proposals(app, (proposal_case,), design=design)
    testbench = (SourceFile("tb.v", "module tb; initial $finish; endmodule"),)
    uploaded_case = VerificationCase("same-id", "Uploaded testbench", testbench, "tb")
    app.session_state["testbench_sources"] = testbench
    app.session_state["testbench_top_module"] = "tb"
    app.session_state["verification_timeout"] = 30.0
    app.session_state["verification_use_expectations"] = False
    app.session_state["ui_case_result"] = CaseResult(
        uploaded_case, CaseOutcome.COMPLETED_WITHOUT_EXPECTATIONS
    )
    app.session_state["ui_verification_snapshot"] = (design, testbench, "tb", 30.0, (), ())
    app.session_state["ui_candidate_reverify_selected_case_ids"] = ("same-id",)
    _open_ai_page(app)

    assert app.session_state["ui_candidate_reverify_eligible_case_ids"] == ()
    assert app.session_state["ui_candidate_reverify_selected_case_ids"] == ()
    assert app.session_state["ui_candidate_reverify_duplicate_case_ids"] == ("same-id",)
    assert not app.exception


def test_reverification_eligibility_excludes_case_with_design_testbench_filename_collision():
    app = AppTest.from_file(str(APP_PATH), default_timeout=15).run()
    design = (SourceFile("dut.v", "module dut; endmodule"),)
    case = VerificationCase(
        "colliding-case",
        "Colliding filenames",
        (SourceFile("dut.v", "module tb; endmodule"),),
        "tb",
        origin=CaseOrigin.AI_PROPOSED,
    )
    _seed_reverification_proposals(app, (case,), design=design)
    _open_ai_page(app)

    assert app.session_state["ui_candidate_reverify_eligible_case_ids"] == ()
    assert not app.exception


@pytest.mark.parametrize("changed_source", ["baseline", "candidate"])
def test_reverification_snapshot_tracks_baseline_and_candidate_contents(changed_source):
    app = AppTest.from_file(str(APP_PATH), default_timeout=15).run()
    case = _reverify_case()
    design = (SourceFile("dut.v", "module dut; endmodule"),)
    _seed_reverification_proposals(app, (case,), design=design)
    app.session_state["ui_candidate_reverify_selected_case_ids"] = (case.case_id,)
    app.run()
    before = app.session_state["ui_candidate_reverify_current_snapshot"]

    if changed_source == "baseline":
        app.session_state["design_sources"] = (SourceFile("dut.v", "module dut; reg q; endmodule"),)
    else:
        app.session_state["candidate_design_sources"] = (
            SourceFile("dut.v", "module dut; reg q; endmodule"),
        )
    app.run()

    after = app.session_state["ui_candidate_reverify_current_snapshot"]
    assert after != before
    if changed_source == "baseline":
        assert app.session_state["ui_candidate_reverify_selected_case_ids"] == ()
        assert app.session_state["ui_candidate_reverify_eligible_case_ids"] == ()
    assert not app.exception


def test_reverification_snapshot_tracks_selection_and_approval_decision_changes():
    app = AppTest.from_file(str(APP_PATH), default_timeout=15).run()
    cases = (_reverify_case("first"), _reverify_case("second"))
    _seed_reverification_proposals(app, cases)
    app.session_state["ui_candidate_reverify_selected_case_ids"] = ("first",)
    app.run()
    before = app.session_state["ui_candidate_reverify_current_snapshot"]
    decisions = dict(app.session_state["ui_candidate_reverify_expectation_approval_decisions"])
    decisions["first"] = {
        **decisions["first"],
        "approved": True,
    }
    app.session_state["ui_candidate_reverify_expectation_approval_decisions"] = decisions
    app.session_state["ui_candidate_reverify_selected_case_ids"] = ("first", "second")
    app.run()

    after = app.session_state["ui_candidate_reverify_current_snapshot"]
    assert after != before
    approvals = app.session_state["ui_candidate_reverify_expectation_approval_decisions"]
    assert approvals["first"]["approved"] is True
    assert approvals["second"]["approved"] is False
    assert not app.exception


def test_reverification_report_is_invalidated_when_inputs_change():
    app = AppTest.from_file(str(APP_PATH), default_timeout=15).run()
    case = _reverify_case()
    _seed_reverification_proposals(app, (case,))
    app.session_state["ui_candidate_reverify_selected_case_ids"] = (case.case_id,)
    app.run()
    snapshot = app.session_state["ui_candidate_reverify_current_snapshot"]
    report = object()
    app.session_state["ui_candidate_reverify_report"] = report
    app.session_state["ui_candidate_reverify_report_snapshot"] = snapshot
    app.run()
    assert app.session_state["ui_candidate_reverify_report"] is report

    app.session_state["candidate_design_sources"] = (
        SourceFile("dut.v", "module dut; wire next_state; endmodule"),
    )
    app.run()

    assert app.session_state["ui_candidate_reverify_report"] is None
    assert app.session_state["ui_candidate_reverify_report_snapshot"] is None
    assert not app.exception


def test_reverification_state_is_isolated_from_ai_and_uploaded_verification_state():
    app = AppTest.from_file(str(APP_PATH), default_timeout=15).run()
    analysis = _sample_analysis()
    uploaded_case = VerificationCase(
        "uploaded-case", "Uploaded testbench", (SourceFile("tb.v", "module tb; endmodule"),), "tb"
    )
    case_result = CaseResult(uploaded_case, CaseOutcome.COMPLETED_WITHOUT_EXPECTATIONS)
    prior_ai_run = VerificationRun((), ())
    app.session_state["ui_ai_analysis"] = analysis
    app.session_state["ui_ai_test_run"] = prior_ai_run
    app.session_state["ui_case_result"] = case_result
    app.session_state["design_sources"] = (SourceFile("dut.v", "module dut; endmodule"),)
    app.session_state["testbench_sources"] = uploaded_case.testbench_sources
    app.session_state["testbench_top_module"] = "tb"
    app.session_state["verification_timeout"] = 30.0
    app.session_state["verification_use_expectations"] = False
    app.session_state["ui_verification_snapshot"] = (
        app.session_state["design_sources"],
        uploaded_case.testbench_sources,
        "tb",
        30.0,
        (),
        (),
    )
    _open_ai_page(app)

    assert app.session_state["ui_ai_analysis"] is analysis
    assert app.session_state["ui_ai_test_run"] is prior_ai_run
    assert app.session_state["ui_case_result"] is case_result
    assert app.session_state["ui_candidate_reverify_eligible_case_ids"] == ("uploaded-case",)
    assert not app.exception


def _select_candidate_reverify_case(app, case_id, *, proposal_index=0):
    widget_key = f"ui_candidate_reverify_select_{proposal_index}_{case_id}"
    next(item for item in app.checkbox if item.key == widget_key).set_value(True)
    app.run()


@pytest.mark.parametrize("approve_expectations", [False, True])
def test_reverification_calls_controller_with_only_selected_cases_and_explicit_approval(
    monkeypatch, approve_expectations
):
    app = AppTest.from_file(str(APP_PATH), default_timeout=15).run()
    first = _reverify_case("first")
    second = _reverify_case("second")
    design = (SourceFile("dut.v", "module dut; endmodule"),)
    candidate = (SourceFile("dut.v", "module dut; wire candidate; endmodule"),)
    _seed_reverification_proposals(app, (first, second), design=design)
    app.session_state["candidate_design_sources"] = candidate
    app.run()
    calls = []
    report = ReverificationReport(
        VerificationRun(design, ()), VerificationRun(candidate, ()), ()
    )

    def reverify(original, proposed, cases, *, approved_expectation_case_ids):
        calls.append((original, proposed, cases, approved_expectation_case_ids))
        return report

    monkeypatch.setattr(controller, "reverify_candidate_design", reverify)
    _select_candidate_reverify_case(app, "first")
    if approve_expectations:
        approval_key = "ui_candidate_reverify_approve_0_first"
        next(item for item in app.checkbox if item.key == approval_key).set_value(True)
        app.run()

    assert calls == []
    app.session_state["ui_candidate_reverify_stale_notice"] = ("Candidate design sources",)
    next(item for item in app.button if item.key == "ui_candidate_reverify_run").click()
    app.run()

    assert len(calls) == 1
    original, proposed, selected_cases, approved_ids = calls[0]
    assert original == design
    assert proposed == candidate
    assert selected_cases == (first,)
    assert selected_cases[0].expected.origin is ExpectationOrigin.AI_PROPOSED
    assert approved_ids == (("first",) if approve_expectations else ())
    assert app.session_state["ui_candidate_reverify_report"] is report
    assert app.session_state["ui_candidate_reverify_stale_notice"] == ()
    assert (
        app.session_state["ui_candidate_reverify_report_snapshot"]
        == app.session_state["ui_candidate_reverify_current_snapshot"]
    )
    assert app.session_state.get("ui_ai_test_run") is None
    app.run()
    assert len(calls) == 1
    assert not app.exception


def test_reverification_can_execute_latest_valid_uploaded_testbench_case(monkeypatch):
    app = AppTest.from_file(str(APP_PATH), default_timeout=15).run()
    baseline = (SourceFile("original.v", "module original; endmodule"),)
    candidate = (SourceFile("candidate.v", "module candidate; endmodule"),)
    _upload_baseline_file(app)
    _candidate_uploader(app).set_value(
        ("candidate.v", b"module candidate; endmodule", "text/plain")
    )
    app.run()
    next(item for item in app.file_uploader if item.key.startswith("testbench_sources_uploader_")).set_value(
        ("tb.v", b"module tb; initial $finish; endmodule", "text/plain")
    )
    app.run()
    next(item for item in app.text_input if item.key == "ui_testbench_top_module_input").set_value("tb")
    app.run()

    expected = ExpectedOutcome(ExpectationOrigin.USER_PROVIDED, markers=("DONE",))
    case = VerificationCase(
        "uploaded-current",
        "Uploaded current testbench",
        (SourceFile("tb.v", "module tb; initial $finish; endmodule"),),
        "tb",
        expected=expected,
    )
    case_result = CaseResult(case, CaseOutcome.EXPECTATIONS_SATISFIED)
    monkeypatch.setattr(controller, "verify_uploaded_sources", lambda *_args, **_kwargs: case_result)
    next(item for item in app.button if item.key == "workspace_verify").click()
    app.run()
    app.run()

    assert "uploaded-current" in app.session_state["ui_candidate_reverify_eligible_case_ids"]
    calls = []
    report = ReverificationReport(VerificationRun(baseline, ()), VerificationRun(candidate, ()), ())

    def reverify(original, proposed, cases, *, approved_expectation_case_ids):
        calls.append((original, proposed, cases, approved_expectation_case_ids))
        return report

    monkeypatch.setattr(controller, "reverify_candidate_design", reverify)
    _select_candidate_reverify_case(app, "uploaded-current", proposal_index="None")
    next(item for item in app.button if item.key == "ui_candidate_reverify_run").click()
    app.run()

    assert calls == [(baseline, candidate, (case,), ())]
    assert app.session_state["ui_case_result"] is case_result
    assert not app.exception


@pytest.mark.parametrize("changed_input", ["baseline", "candidate"])
def test_reverification_rejects_selection_after_snapshot_changes(monkeypatch, changed_input):
    app = AppTest.from_file(str(APP_PATH), default_timeout=15).run()
    case = _reverify_case("selected")
    design = (SourceFile("dut.v", "module dut; endmodule"),)
    _seed_reverification_proposals(app, (case,), design=design)
    app.run()
    calls = []
    monkeypatch.setattr(
        controller,
        "reverify_candidate_design",
        lambda *args, **kwargs: calls.append((args, kwargs)),
    )
    _select_candidate_reverify_case(app, "selected")

    if changed_input == "baseline":
        app.session_state["design_sources"] = (
            SourceFile("dut.v", "module dut; reg next_state; endmodule"),
        )
    else:
        app.session_state["candidate_design_sources"] = (
            SourceFile("dut.v", "module candidate; endmodule"),
        )
    app.run()

    assert app.session_state["ui_candidate_reverify_selected_case_ids"] == ()
    assert next(item for item in app.button if item.key == "ui_candidate_reverify_run").disabled
    assert calls == []
    assert not app.exception


@pytest.mark.parametrize(
    ("failure", "category"),
    [
        (AIControllerError("invalid_input", "The selected verification inputs are invalid."), "invalid_input"),
        (RuntimeError("private backend failure details"), "verification_failure"),
    ],
)
def test_reverification_controller_failures_are_safe_and_isolated(
    monkeypatch, failure, category
):
    app = AppTest.from_file(str(APP_PATH), default_timeout=15).run()
    case = _reverify_case("failure-case", expected=False)
    design = (SourceFile("dut.v", "module dut; endmodule"),)
    _seed_reverification_proposals(app, (case,), design=design)
    app.session_state["candidate_design_sources"] = (
        SourceFile("dut.v", "module dut; wire candidate; endmodule"),
    )
    analysis = _sample_analysis()
    existing_case = VerificationCase(
        "uploaded", "Uploaded", (SourceFile("tb.v", "module tb; endmodule"),), "tb"
    )
    existing_case_result = CaseResult(existing_case, CaseOutcome.COMPLETED_WITHOUT_EXPECTATIONS)
    prior_ai_run = VerificationRun((), ())
    app.session_state["ui_ai_analysis"] = analysis
    app.session_state["ui_ai_test_run"] = prior_ai_run
    app.session_state["ui_case_result"] = existing_case_result
    app.run()

    def fail(*_args, **_kwargs):
        raise failure

    monkeypatch.setattr(controller, "reverify_candidate_design", fail)
    _select_candidate_reverify_case(app, "failure-case")
    next(item for item in app.button if item.key == "ui_candidate_reverify_run").click()
    app.run()

    error_state = app.session_state["ui_candidate_reverify_error"]
    assert error_state[1] == category
    assert "private backend failure details" not in error_state[2]
    assert app.session_state["ui_candidate_reverify_report"] is None
    assert app.session_state["ui_ai_analysis"] is analysis
    assert app.session_state["ui_ai_test_run"] is prior_ai_run
    assert app.session_state["ui_case_result"] is existing_case_result
    assert any(category.replace("_", " ").title() in item.value for item in app.error)
    assert not app.exception


def _comparison_result(case_id, outcome):
    case = VerificationCase(
        case_id,
        case_id,
        (SourceFile(f"{case_id}.v", "module tb; endmodule"),),
        "tb",
    )
    return CaseResult(case, outcome)


@pytest.mark.parametrize(
    ("kind", "baseline_outcome", "candidate_outcome", "expected_key"),
    [
        (
            ComparisonKind.UNCHANGED,
            CaseOutcome.EXPECTATIONS_SATISFIED,
            CaseOutcome.EXPECTATIONS_SATISFIED,
            "unchanged_passing",
        ),
        (
            ComparisonKind.UNCHANGED,
            CaseOutcome.EXPECTATIONS_FAILED,
            CaseOutcome.EXPECTATIONS_FAILED,
            "unchanged_failing",
        ),
        (
            ComparisonKind.REGRESSION,
            CaseOutcome.EXPECTATIONS_SATISFIED,
            CaseOutcome.SIMULATION_FAILED,
            "regression",
        ),
        (
            ComparisonKind.IMPROVEMENT,
            CaseOutcome.COMPILE_FAILED,
            CaseOutcome.EXPECTATIONS_SATISFIED,
            "improvement",
        ),
        (
            ComparisonKind.NOT_EVALUABLE,
            CaseOutcome.EXPECTATIONS_SATISFIED,
            CaseOutcome.SIMULATION_FAILED,
            "not_evaluable",
        ),
    ],
)
def test_comparison_summary_counts_use_classification_and_actual_outcomes(
    kind, baseline_outcome, candidate_outcome, expected_key
):
    comparison = CaseComparison(
        "case",
        kind,
        _comparison_result("case", baseline_outcome),
        _comparison_result("case", candidate_outcome),
        "test reason",
    )

    counts = _comparison_summary_counts((comparison,))

    assert counts[expected_key] == 1
    assert sum(counts.values()) == 1


@pytest.mark.parametrize("missing_side", ["baseline", "candidate"])
def test_comparison_summary_counts_missing_result_as_not_evaluable(missing_side):
    baseline = _comparison_result("case", CaseOutcome.EXPECTATIONS_SATISFIED)
    candidate = _comparison_result("case", CaseOutcome.EXPECTATIONS_SATISFIED)
    comparison = CaseComparison(
        "case",
        ComparisonKind.UNCHANGED,
        None if missing_side == "baseline" else baseline,
        None if missing_side == "candidate" else candidate,
        "missing result",
    )

    counts = _comparison_summary_counts((comparison,))

    assert counts["not_evaluable"] == 1
    assert counts["unchanged_passing"] == 0


def test_comparison_summary_counts_missing_outcome_as_not_evaluable():
    comparison = CaseComparison(
        "case",
        ComparisonKind.UNCHANGED,
        _comparison_result("case", CaseOutcome.EXPECTATIONS_SATISFIED),
        _comparison_result("case", None),
        "missing outcome",
    )

    counts = _comparison_summary_counts((comparison,))

    assert counts["not_evaluable"] == 1
    assert counts["unchanged_passing"] == 0


def test_comparison_summary_counts_aggregate_multiple_records_without_inference():
    comparisons = (
        CaseComparison(
            "pp", ComparisonKind.UNCHANGED,
            _comparison_result("pp", CaseOutcome.EXPECTATIONS_SATISFIED),
            _comparison_result("pp", CaseOutcome.EXPECTATIONS_SATISFIED), "same pass",
        ),
        CaseComparison(
            "ff", ComparisonKind.UNCHANGED,
            _comparison_result("ff", CaseOutcome.EXPECTATIONS_FAILED),
            _comparison_result("ff", CaseOutcome.EXPECTATIONS_FAILED), "same fail",
        ),
        CaseComparison(
            "better", ComparisonKind.IMPROVEMENT,
            _comparison_result("better", CaseOutcome.COMPILE_FAILED),
            _comparison_result("better", CaseOutcome.EXPECTATIONS_SATISFIED), "improved",
        ),
        CaseComparison(
            "worse", ComparisonKind.REGRESSION,
            _comparison_result("worse", CaseOutcome.EXPECTATIONS_SATISFIED),
            _comparison_result("worse", CaseOutcome.EXPECTATIONS_FAILED), "regressed",
        ),
        CaseComparison("unknown", ComparisonKind.NOT_EVALUABLE, None, None, "unavailable"),
    )

    counts = _comparison_summary_counts(comparisons)

    assert counts == {
        "unchanged_passing": 1,
        "unchanged_failing": 1,
        "improvement": 1,
        "regression": 1,
        "not_evaluable": 1,
    }
    assert sum(counts.values()) == len(comparisons)


def test_comparison_summary_metrics_render_expected_counts():
    app = AppTest.from_file(str(APP_PATH), default_timeout=15).run()
    comparisons = (
        CaseComparison(
            "pass-pass", ComparisonKind.UNCHANGED,
            _comparison_result("pass-pass", CaseOutcome.EXPECTATIONS_SATISFIED),
            _comparison_result("pass-pass", CaseOutcome.EXPECTATIONS_SATISFIED), "same pass",
        ),
        CaseComparison(
            "fail-fail", ComparisonKind.UNCHANGED,
            _comparison_result("fail-fail", CaseOutcome.EXPECTATIONS_FAILED),
            _comparison_result("fail-fail", CaseOutcome.EXPECTATIONS_FAILED), "same fail",
        ),
        CaseComparison(
            "improved", ComparisonKind.IMPROVEMENT,
            _comparison_result("improved", CaseOutcome.COMPILE_FAILED),
            _comparison_result("improved", CaseOutcome.EXPECTATIONS_SATISFIED), "improved",
        ),
        CaseComparison(
            "regressed", ComparisonKind.REGRESSION,
            _comparison_result("regressed", CaseOutcome.EXPECTATIONS_SATISFIED),
            _comparison_result("regressed", CaseOutcome.SIMULATION_FAILED), "regressed",
        ),
        CaseComparison(
            "missing", ComparisonKind.UNCHANGED,
            _comparison_result("missing", CaseOutcome.EXPECTATIONS_SATISFIED),
            None, "missing result",
        ),
        CaseComparison(
            "unknown", ComparisonKind.UNCHANGED,
            _comparison_result("unknown", CaseOutcome.EXPECTATIONS_SATISFIED),
            _comparison_result("unknown", None), "unknown outcome",
        ),
    )
    report = ReverificationReport(
        VerificationRun((), ()), VerificationRun((), ()), comparisons
    )
    app.session_state["design_sources"] = (SourceFile("dut.v", "module dut; endmodule"),)
    app.session_state["candidate_design_sources"] = (
        SourceFile("dut.v", "module dut; wire candidate; endmodule"),
    )
    app.run()
    snapshot = app.session_state["ui_candidate_reverify_current_snapshot"]
    app.session_state["ui_candidate_reverify_report"] = report
    app.session_state["ui_candidate_reverify_report_snapshot"] = snapshot
    app.run()

    metrics = {metric.label: metric.value for metric in app.metric}
    assert metrics == {
        "Unchanged passing": "1",
        "Unchanged failing": "1",
        "Improvements": "1",
        "Regressions": "1",
        "Not evaluable": "2",
    }
    assert any(
        "unavailable" in item.value.lower()
        for collection in (app.markdown, app.info, app.warning)
        for item in collection
    )
    assert not app.exception


def test_comparison_details_render_labelled_evidence_and_backend_classifications():
    app = AppTest.from_file(str(APP_PATH), default_timeout=15).run()
    baseline_sources = (SourceFile("dut.v", "module dut; endmodule"),)
    candidate_sources = (SourceFile("dut.v", "module dut; wire changed; endmodule"),)
    app.session_state["design_sources"] = baseline_sources
    app.session_state["candidate_design_sources"] = candidate_sources
    app.run()

    def case_result(case_id, outcome, *, compilation=None, simulation=None):
        case = VerificationCase(
            case_id,
            case_id,
            (SourceFile(f"{case_id}.v", "module tb; endmodule"),),
            "tb",
        )
        return CaseResult(case, outcome, compilation, simulation)

    baseline_compile = CompilationResult(
        CompilationStatus.FAILED,
        (),
        "tb",
        None,
        ("iverilog",),
        returncode=1,
        stderr="BASELINE_COMPILER_DIAGNOSTIC",
    )
    candidate_compile = CompilationResult(
        CompilationStatus.SUCCEEDED,
        (),
        "tb",
        None,
        ("iverilog",),
        returncode=0,
        stdout="CANDIDATE_COMPILER_OUTPUT",
    )
    baseline_simulation = SimulationResult(
        SimulationStatus.SUCCEEDED,
        Path("baseline.vvp"),
        ("vvp", "baseline.vvp"),
        returncode=0,
        stdout="BASELINE_SIMULATION_OUTPUT",
    )
    candidate_simulation = SimulationResult(
        SimulationStatus.FAILED,
        Path("candidate.vvp"),
        ("vvp", "candidate.vvp"),
        returncode=1,
        stderr="CANDIDATE_SIMULATION_DIAGNOSTIC",
    )
    comparisons = (
        CaseComparison(
            "unchanged", ComparisonKind.UNCHANGED,
            case_result("unchanged", CaseOutcome.EXPECTATIONS_SATISFIED,
                        compilation=baseline_compile, simulation=baseline_simulation),
            case_result("unchanged", CaseOutcome.EXPECTATIONS_SATISFIED,
                        compilation=candidate_compile, simulation=candidate_simulation),
            "Backend reason: outcomes match.",
        ),
        CaseComparison(
            "improved", ComparisonKind.IMPROVEMENT,
            case_result("improved", CaseOutcome.COMPILE_FAILED, compilation=baseline_compile),
            case_result("improved", CaseOutcome.EXPECTATIONS_SATISFIED,
                        compilation=candidate_compile, simulation=baseline_simulation),
            "Backend reason: candidate satisfied expectations.",
        ),
        CaseComparison(
            "regressed", ComparisonKind.REGRESSION,
            case_result("regressed", CaseOutcome.EXPECTATIONS_SATISFIED,
                        compilation=baseline_compile, simulation=baseline_simulation),
            case_result("regressed", CaseOutcome.SIMULATION_FAILED,
                        compilation=candidate_compile, simulation=candidate_simulation),
            "Backend reason: candidate did not satisfy expectations.",
        ),
        CaseComparison(
            "not-evaluable", ComparisonKind.NOT_EVALUABLE,
            None,
            case_result("not-evaluable", CaseOutcome.COMPLETED_WITHOUT_EXPECTATIONS),
            "Backend reason: a result is missing.",
        ),
    )
    report = ReverificationReport(
        VerificationRun(baseline_sources, ()),
        VerificationRun(candidate_sources, ()),
        comparisons,
    )
    snapshot = app.session_state["ui_candidate_reverify_current_snapshot"]
    app.session_state["ui_candidate_reverify_report"] = report
    app.session_state["ui_candidate_reverify_report_snapshot"] = snapshot
    app.run()

    markdown = "\n".join(item.value for item in app.markdown)
    visible_text = "\n".join(
        item.value
        for collection in (app.markdown, app.caption, app.info, app.warning, app.success, app.error, app.code)
        for item in collection
    )
    for classification in ("UNCHANGED", "IMPROVEMENT", "REGRESSION", "NOT_EVALUABLE"):
        assert f"`{classification}`" in markdown
    for reason in (
        "Backend reason: outcomes match.",
        "Backend reason: candidate satisfied expectations.",
        "Backend reason: candidate did not satisfy expectations.",
        "Backend reason: a result is missing.",
    ):
        assert reason in markdown
    assert "Baseline design" in markdown
    assert "Candidate design" in markdown
    assert "same verification outcome category" in visible_text
    assert "logs, and other tool evidence may still differ" in visible_text
    assert "BASELINE_COMPILER_DIAGNOSTIC" in visible_text
    assert "BASELINE_SIMULATION_OUTPUT" in visible_text
    assert "CANDIDATE_COMPILER_OUTPUT" in visible_text
    assert "CANDIDATE_SIMULATION_DIAGNOSTIC" in visible_text
    assert "Compiler evidence unavailable." in visible_text
    assert "Simulation evidence unavailable." in visible_text
    assert "Verification result unavailable" in visible_text
    assert "This comparison could not be evaluated" in visible_text

    def rendered_block_text(block):
        values = []
        value = getattr(block, "value", None)
        if isinstance(value, str):
            values.append(value)
        children = getattr(block, "children", {})
        if isinstance(children, dict):
            for child in children.values():
                values.extend(rendered_block_text(child))
        return values

    comparison_column_text = [
        "\n".join(rendered_block_text(column)) for column in app.columns
    ]
    baseline_panel = next(
        text for text in comparison_column_text if "#### Baseline design" in text
    )
    candidate_panel = next(
        text for text in comparison_column_text if "#### Candidate design" in text
    )
    assert "BASELINE_COMPILER_DIAGNOSTIC" in baseline_panel
    assert "BASELINE_SIMULATION_OUTPUT" in baseline_panel
    assert "CANDIDATE_COMPILER_OUTPUT" in candidate_panel
    assert "CANDIDATE_SIMULATION_DIAGNOSTIC" in candidate_panel
    assert "CANDIDATE_COMPILER_OUTPUT" not in baseline_panel
    assert "CANDIDATE_SIMULATION_DIAGNOSTIC" not in baseline_panel
    assert "BASELINE_COMPILER_DIAGNOSTIC" not in candidate_panel
    assert "BASELINE_SIMULATION_OUTPUT" not in candidate_panel
    assert not app.exception


@pytest.mark.parametrize(
    ("snapshot_index", "expected_category"),
    [
        (0, "Baseline design sources"),
        (1, "Candidate design sources"),
        (2, "Selected verification cases"),
        (3, "Selected verification cases"),
        (4, "AI expectation approval decisions"),
        (5, "Uploaded testbench inputs or freshness"),
        (6, "Uploaded testbench inputs or freshness"),
        (7, "Uploaded testbench inputs or freshness"),
    ],
)
def test_reverification_stale_categories_identify_each_snapshot_group(
    snapshot_index, expected_category
):
    verification = (
        (("dut.v", "module dut; endmodule"),),
        (("tb.v", "module tb; endmodule"),),
        "tb", 30.0, (), (),
    )
    previous = (
        "baseline", "candidate", ("case",), ("fingerprint",), ("approval",),
        verification, verification, "uploaded-result-id",
    )
    current = list(previous)
    current[snapshot_index] = ("changed",)

    assert _candidate_reverification_stale_categories(previous, tuple(current)) == (
        expected_category,
    )


def test_baseline_only_change_without_uploaded_result_has_no_testbench_category():
    verification = ("baseline-source", ("tb.v",), "tb", 30.0, (), ())
    previous = ("baseline-source", "candidate", (), (), (), None, verification, None)
    current = ("new-baseline", "candidate", (), (), (), None,
               ("new-baseline", ("tb.v",), "tb", 30.0, (), ()), None)

    assert _candidate_reverification_stale_categories(previous, current) == (
        "Baseline design sources",
    )


def test_uploaded_testbench_input_and_freshness_changes_require_existing_result():
    saved = ("baseline", ("tb.v",), "tb", 30.0, (), ())
    current = ("baseline", ("tb.v",), "tb", 30.0, (), ())
    previous = ("baseline", "candidate", (), (), (), saved, current, "result-1")
    changed_inputs = ("baseline", ("tb2.v",), "tb", 30.0, (), ())
    input_change = ("baseline", "candidate", (), (), (), saved, changed_inputs, "result-1")
    changed_freshness = ("baseline", "candidate", (), (), (), None, current, "result-1")

    assert _candidate_reverification_stale_categories(previous, input_change) == (
        "Uploaded testbench inputs or freshness",
    )
    assert _candidate_reverification_stale_categories(previous, changed_freshness) == (
        "Uploaded testbench inputs or freshness",
    )


def test_reverification_stale_categories_report_multiple_simultaneous_changes():
    previous = ("baseline", "candidate", ("case",), ("fingerprint",), ("approval",),
                ("saved verification",), ("current verification",), "uploaded result")
    current = ("new baseline", "candidate", ("other case",), ("fingerprint",),
               ("approval changed",), ("saved verification",), ("current verification",),
               "uploaded result")

    assert _candidate_reverification_stale_categories(previous, current) == (
        "Baseline design sources",
        "Selected verification cases",
        "AI expectation approval decisions",
    )


def test_reverification_unchanged_report_has_no_stale_notice():
    app = AppTest.from_file(str(APP_PATH), default_timeout=15).run()
    app.session_state["design_sources"] = (SourceFile("dut.v", "module dut; endmodule"),)
    app.session_state["candidate_design_sources"] = (
        SourceFile("dut.v", "module dut; wire candidate; endmodule"),
    )
    app.run()
    report = ReverificationReport(VerificationRun((), ()), VerificationRun((), ()), ())
    app.session_state["ui_candidate_reverify_report"] = report
    app.session_state["ui_candidate_reverify_report_snapshot"] = (
        app.session_state["ui_candidate_reverify_current_snapshot"]
    )
    app.run()

    assert app.session_state["ui_candidate_reverify_report"] is report
    assert app.session_state["ui_candidate_reverify_stale_notice"] == ()
    assert not any("previous comparison is stale" in item.value.lower() for item in app.warning)
    assert not app.exception


def test_reverification_stale_notice_preserves_reasons_and_hides_old_report():
    app = AppTest.from_file(str(APP_PATH), default_timeout=15).run()
    app.session_state["design_sources"] = (SourceFile("dut.v", "module dut; endmodule"),)
    app.session_state["candidate_design_sources"] = (
        SourceFile("dut.v", "module dut; wire candidate; endmodule"),
    )
    app.run()
    stale_report = ReverificationReport(
        VerificationRun((), ()),
        VerificationRun((), ()),
        (CaseComparison("old-case", ComparisonKind.UNCHANGED, None, None, "old evidence"),),
    )
    app.session_state["ui_candidate_reverify_report"] = stale_report
    app.session_state["ui_candidate_reverify_report_snapshot"] = (
        app.session_state["ui_candidate_reverify_current_snapshot"]
    )
    app.run()
    app.session_state["candidate_design_sources"] = (
        SourceFile("dut.v", "module dut; reg candidate; endmodule"),
    )
    app.run()

    assert app.session_state["ui_candidate_reverify_report"] is None
    assert app.session_state["ui_candidate_reverify_report_snapshot"] is None
    assert app.session_state["ui_candidate_reverify_stale_notice"] == (
        "Candidate design sources",
    )
    rendered_text = [
        item.value
        for collection in (app.warning, app.caption, app.markdown, app.info)
        for item in collection
    ]
    assert any(
        "Candidate design sources" in text
        and "run candidate re-verification again" in text.lower()
        for text in rendered_text
    )
    assert not any("old-case" in item.label for item in app.expander)
    assert not app.exception


def _seed_current_comparison_with_visible_evidence(app):
    baseline_result = _comparison_result("old-case", CaseOutcome.EXPECTATIONS_SATISFIED)
    candidate_result = _comparison_result("old-case", CaseOutcome.SIMULATION_FAILED)
    report = ReverificationReport(
        VerificationRun(app.session_state["design_sources"], (baseline_result,)),
        VerificationRun(app.session_state["candidate_design_sources"], (candidate_result,)),
        (
            CaseComparison(
                "old-case", ComparisonKind.REGRESSION, baseline_result,
                candidate_result, "old comparison evidence",
            ),
        ),
    )
    app.session_state["ui_candidate_reverify_report"] = report
    app.session_state["ui_candidate_reverify_report_snapshot"] = (
        app.session_state["ui_candidate_reverify_current_snapshot"]
    )
    app.run()
    assert any("old-case" in item.label for item in app.expander)
    return report


@pytest.mark.parametrize(
    ("changed_category", "expected_notice"),
    [
        ("baseline", "Baseline design sources"),
        ("candidate", "Candidate design sources"),
        ("selected_case", "Selected verification cases"),
        ("approval", "AI expectation approval decisions"),
        ("uploaded_testbench", "Uploaded testbench inputs or freshness"),
    ],
)
def test_stale_comparison_warning_covers_each_input_category(
    changed_category, expected_notice
):
    app = AppTest.from_file(str(APP_PATH), default_timeout=15).run()
    baseline = (SourceFile("dut.v", "module dut; endmodule"),)
    candidate = (SourceFile("dut.v", "module dut; wire candidate; endmodule"),)
    app.session_state["design_sources"] = baseline
    app.session_state["candidate_design_sources"] = candidate

    if changed_category in {"selected_case", "approval"}:
        case = _reverify_case("selected-for-stale")
        _seed_reverification_proposals(app, (case,), design=baseline)
        app.session_state["ui_candidate_reverify_selected_case_ids"] = ()
    elif changed_category == "uploaded_testbench":
        testbench = (SourceFile("tb.v", "module tb; initial $finish; endmodule"),)
        app.session_state["testbench_sources"] = testbench
        app.session_state["testbench_top_module"] = "tb"
        app.session_state["verification_timeout"] = 30.0
        app.session_state["verification_use_expectations"] = False
        app.session_state["ui_verification_snapshot"] = (
            baseline, testbench, "tb", 30.0, (), ()
        )
        uploaded_case = VerificationCase("uploaded", "Uploaded testbench", testbench, "tb")
        app.session_state["ui_case_result"] = CaseResult(
            uploaded_case, CaseOutcome.COMPLETED_WITHOUT_EXPECTATIONS
        )

    app.run()
    if changed_category in {"selected_case", "approval"}:
        _select_candidate_reverify_case(app, "selected-for-stale")
        if changed_category == "approval":
            approval = next(
                item for item in app.checkbox
                if item.key == "ui_candidate_reverify_approve_0_selected-for-stale"
            )
            approval.set_value(True)
            app.run()

    report = _seed_current_comparison_with_visible_evidence(app)
    if changed_category == "baseline":
        app.session_state["design_sources"] = (
            SourceFile("dut.v", "module dut; reg baseline_change; endmodule"),
        )
    elif changed_category == "candidate":
        app.session_state["candidate_design_sources"] = (
            SourceFile("dut.v", "module dut; reg candidate_change; endmodule"),
        )
    elif changed_category == "selected_case":
        selection = next(
            item for item in app.checkbox
            if item.key == "ui_candidate_reverify_select_0_selected-for-stale"
        )
        selection.set_value(False)
    elif changed_category == "approval":
        approval = next(
            item for item in app.checkbox
            if item.key == "ui_candidate_reverify_approve_0_selected-for-stale"
        )
        approval.set_value(False)
    else:
        app.session_state["testbench_sources"] = (
            SourceFile("tb.v", "module tb; initial begin #1; $finish; end endmodule"),
        )
    app.run()

    assert app.session_state["ui_candidate_reverify_report"] is None
    assert app.session_state["ui_candidate_reverify_report_snapshot"] is None
    assert expected_notice in app.session_state["ui_candidate_reverify_stale_notice"]
    assert not any("old-case" in item.label for item in app.expander)
    rendered_text = [
        item.value
        for collection in (app.warning, app.caption, app.markdown, app.info)
        for item in collection
    ]
    assert any(
        expected_notice in text
        and "run candidate re-verification again" in text.lower()
        for text in rendered_text
    )
    assert not any("old comparison evidence" in text.lower() for text in rendered_text)

    app.run()
    persisted_text = [
        item.value
        for collection in (app.warning, app.caption, app.markdown, app.info)
        for item in collection
    ]
    assert any(expected_notice in text for text in persisted_text)
    assert app.session_state["ui_candidate_reverify_report"] is None
    assert not any("old-case" in item.label for item in app.expander)
    assert app.session_state["ui_candidate_reverify_report"] is None
    assert app.session_state["ui_candidate_reverify_stale_notice"]
    assert report is not None
    assert not app.exception
