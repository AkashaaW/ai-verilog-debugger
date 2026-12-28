"""Streamlit application navigation regression tests."""

from pathlib import Path

from streamlit.testing.v1 import AppTest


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
