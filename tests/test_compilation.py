"""Unit and Icarus integration tests for the compilation engine."""

import shutil
import subprocess
from pathlib import Path

import pytest

from verilog_debugger.engines import (
    CompilationErrorCategory,
    CompilationStatus,
    compile_verilog,
)


@pytest.fixture
def source_file(tmp_path: Path) -> Path:
    source = tmp_path / "counter.v"
    source.write_text("module counter; endmodule\n", encoding="utf-8")
    return source


def test_success_returns_structured_result_and_builds_command(monkeypatch, source_file):
    monkeypatch.setattr("verilog_debugger.engines.compilation.shutil.which", lambda _: "iverilog")
    calls = []

    def fake_run(command, **kwargs):
        calls.append((command, kwargs))
        return subprocess.CompletedProcess(command, 0, "compiled", "")

    monkeypatch.setattr("verilog_debugger.engines.compilation.subprocess.run", fake_run)

    result = compile_verilog(source_file, top_module="counter")

    assert result.status is CompilationStatus.SUCCEEDED
    assert result.succeeded and result.success
    assert result.source_files == (source_file,)
    assert result.top_module == "counter"
    assert result.output_file == source_file.with_suffix(".vvp")
    assert result.returncode == 0
    assert result.stdout == "compiled"
    assert result.stderr == ""
    assert result.error_category is None
    assert result.message is None
    assert result.duration_seconds is not None and result.duration_seconds >= 0
    assert result.command == tuple(calls[0][0])
    assert calls[0][0] == [
        "iverilog",
        "-o",
        str(source_file.with_suffix(".vvp")),
        "-s",
        "counter",
        str(source_file),
    ]
    assert calls[0][1]["capture_output"] is True
    assert calls[0][1]["timeout"] == 30.0
    assert calls[0][1].get("shell", False) is False


def test_compiler_failure_is_distinct_from_execution_error(monkeypatch, source_file):
    monkeypatch.setattr("verilog_debugger.engines.compilation.shutil.which", lambda _: "iverilog")
    monkeypatch.setattr(
        "verilog_debugger.engines.compilation.subprocess.run",
        lambda command, **kwargs: subprocess.CompletedProcess(command, 2, "", "syntax error"),
    )

    result = compile_verilog(source_file, output_file="build/design.vvp")

    assert result.status is CompilationStatus.FAILED
    assert result.error_category is CompilationErrorCategory.COMPILER
    assert not result.success
    assert result.stderr == "syntax error"
    assert result.returncode == 2
    assert result.output_file == Path("build/design.vvp")
    assert "return code 2" in result.message


def test_missing_source_returns_input_error_without_starting_process(tmp_path, monkeypatch):
    def unexpected_which(_):
        pytest.fail("compiler lookup should not occur when a source is missing")

    monkeypatch.setattr("verilog_debugger.engines.compilation.shutil.which", unexpected_which)

    result = compile_verilog(tmp_path / "absent.v")

    assert result.status is CompilationStatus.INPUT_ERROR
    assert result.error_category is CompilationErrorCategory.INPUT
    assert result.returncode is None
    assert "not found" in result.message


def test_empty_sources_returns_input_error():
    result = compile_verilog([])

    assert result.status is CompilationStatus.INPUT_ERROR
    assert result.source_files == ()
    assert "At least one" in result.message


def test_missing_compiler_is_reported(monkeypatch, source_file):
    monkeypatch.setattr("verilog_debugger.engines.compilation.shutil.which", lambda _: None)

    result = compile_verilog(source_file, compiler="iverilog")

    assert result.status is CompilationStatus.TOOL_NOT_FOUND
    assert result.error_category is CompilationErrorCategory.TOOL_UNAVAILABLE
    assert result.returncode is None
    assert result.command[0] == "iverilog"
    assert "PATH" in result.message


def test_timeout_preserves_partial_process_output(monkeypatch, source_file):
    monkeypatch.setattr("verilog_debugger.engines.compilation.shutil.which", lambda _: "iverilog")

    def timed_out(command, **kwargs):
        raise subprocess.TimeoutExpired(
            command,
            kwargs["timeout"],
            output=b"working",
            stderr=b"waiting",
        )

    monkeypatch.setattr("verilog_debugger.engines.compilation.subprocess.run", timed_out)

    result = compile_verilog(source_file, timeout_seconds=2)

    assert result.status is CompilationStatus.TIMED_OUT
    assert result.error_category is CompilationErrorCategory.TIMEOUT
    assert result.stdout == "working"
    assert result.stderr == "waiting"
    assert result.returncode is None
    assert result.duration_seconds is not None
    assert "2-second timeout" in result.message


def test_unexpected_process_error_is_returned(monkeypatch, source_file):
    monkeypatch.setattr("verilog_debugger.engines.compilation.shutil.which", lambda _: "iverilog")

    def fail_to_execute(command, **kwargs):
        raise PermissionError("access denied")

    monkeypatch.setattr(
        "verilog_debugger.engines.compilation.subprocess.run", fail_to_execute
    )

    result = compile_verilog(source_file)

    assert result.status is CompilationStatus.EXECUTION_ERROR
    assert result.error_category is CompilationErrorCategory.EXECUTION
    assert result.returncode is None
    assert "access denied" in result.message


def test_invalid_top_module_is_rejected(source_file, monkeypatch):
    monkeypatch.setattr("verilog_debugger.engines.compilation.shutil.which", lambda _: "iverilog")

    result = compile_verilog(source_file, top_module="bad;name")

    assert result.status is CompilationStatus.INPUT_ERROR
    assert result.error_category is CompilationErrorCategory.INPUT
    assert result.top_module == "bad;name"


@pytest.mark.skipif(shutil.which("iverilog") is None, reason="Icarus Verilog is not installed")
def test_real_iverilog_compiles_multiple_sources_with_top_and_output_path(tmp_path):
    helper_source = tmp_path / "helper module.v"
    helper_source.write_text("module helper; endmodule\n", encoding="utf-8")
    top_source = tmp_path / "top module.v"
    top_source.write_text(
        'module top; initial $display("compile passed"); endmodule\n',
        encoding="utf-8",
    )
    output_file = tmp_path / "compiled design.vvp"

    result = compile_verilog(
        [helper_source, top_source],
        top_module="top",
        output_file=output_file,
    )

    assert result.succeeded
    assert result.top_module == "top"
    assert result.source_files == (helper_source, top_source)
    assert result.output_file == output_file
    assert result.returncode == 0
    assert output_file.is_file()
    assert result.duration_seconds is not None
    assert "-s" in result.command
    assert result.command[-2:] == (str(helper_source), str(top_source))


@pytest.mark.skipif(shutil.which("iverilog") is None, reason="Icarus Verilog is not installed")
def test_real_iverilog_reports_invalid_verilog(tmp_path):
    invalid_source = tmp_path / "invalid.v"
    invalid_source.write_text("module top(\n", encoding="utf-8")

    result = compile_verilog(invalid_source)

    assert result.status is CompilationStatus.FAILED
    assert result.error_category is CompilationErrorCategory.COMPILER
    assert result.returncode != 0
    assert result.stderr
    assert result.message
