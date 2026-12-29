"""Streamlit application navigation regression tests."""

from pathlib import Path

import pytest
from streamlit.testing.v1 import AppTest

from verilog_debugger.ai import AIAnalysis, Confidence, CorrectionSuggestion, EvidenceReference, IdentifiedIssue
from verilog_debugger.engines.compilation import CompilationResult, CompilationStatus
from verilog_debugger.engines.simulation import SimulationResult, SimulationStatus
from verilog_debugger.ui import controller
from verilog_debugger.ui.controller import AIControllerError
from verilog_debugger.verification.models import CaseOutcome, CaseResult, SourceFile, VerificationCase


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
    upload_calls = []

    def uploaded_sources(_uploaded):
        upload_calls.append(True)
        return sources if len(upload_calls) % 2 == 1 else ()

    monkeypatch.setattr(controller, "uploaded_files_to_sources", uploaded_sources)
    monkeypatch.setattr(controller, "compile_uploaded_sources", lambda *_args, **_kwargs: _failed_compilation())
    app = AppTest.from_file(str(APP_PATH), default_timeout=15).run()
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
