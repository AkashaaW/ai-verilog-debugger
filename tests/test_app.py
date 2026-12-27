"""Tests for the basic application entry point."""

from verilog_debugger.app import main


def test_main_reports_foundation_status(capsys):
    assert main() == 0

    output = capsys.readouterr().out
    assert "foundation is ready" in output
    assert "not implemented yet" in output
