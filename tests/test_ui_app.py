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
from verilog_debugger.verification.models import (
    CaseOrigin,
    CaseOutcome,
    CaseResult,
    ExpectationOrigin,
    ExpectedOutcome,
    SourceFile,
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
