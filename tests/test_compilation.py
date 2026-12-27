"""Tests for Icarus Verilog compilation result handling."""

import subprocess
import shutil
from pathlib import Path

import pytest

from verilog_debugger.engines.compilation import (
    CompilationStatus,
    compile_verilog,
)


@pytest.fixture
def source_file(tmp_path: Path) -> Path:
    source = tmp_path / "counter.v"
    source.write_text("module counter; endmodule\n", encoding="utf-8")
    return source


def test_success_builds_command_and_captures_output(monkeypatch, source_file):
    monkeypatch.setattr("verilog_debugger.engines.compilation.shutil.which", lambda _: "iverilog")
    calls = []

    def fake_run(command, **kwargs):
        calls.append((command, kwargs))
        return subprocess.CompletedProcess(command, 0, "compiled", "")

    monkeypatch.setattr("verilog_debugger.engines.compilation.subprocess.run", fake_run)

    result = compile_verilog(source_file, top_module="counter")

    assert result.status is CompilationStatus.SUCCEEDED
    assert result.succeeded
    assert result.stdout == "compiled"
    assert result.returncode == 0
    assert result.output_file == source_file.with_suffix(".vvp")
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


def test_compiler_failure_preserves_diagnostics(monkeypatch, source_file):
    monkeypatch.setattr("verilog_debugger.engines.compilation.shutil.which", lambda _: "iverilog")
    monkeypatch.setattr(
        "verilog_debugger.engines.compilation.subprocess.run",
        lambda command, **kwargs: subprocess.CompletedProcess(command, 2, "", "syntax error"),
    )

    result = compile_verilog(source_file, output_file="build/design.vvp")

    assert result.status is CompilationStatus.FAILED
    assert not result.succeeded
    assert result.stderr == "syntax error"
    assert result.returncode == 2
    assert result.output_file == Path("build/design.vvp")


def test_missing_source_returns_input_error(tmp_path, monkeypatch):
    monkeypatch.setattr("verilog_debugger.engines.compilation.shutil.which", lambda _: "iverilog")

    result = compile_verilog(tmp_path / "absent.v")

    assert result.status is CompilationStatus.INPUT_ERROR
    assert "not found" in result.message


def test_missing_compiler_is_reported(monkeypatch, source_file):
    monkeypatch.setattr("verilog_debugger.engines.compilation.shutil.which", lambda _: None)

    result = compile_verilog(source_file, compiler="iverilog")

    assert result.status is CompilationStatus.TOOL_NOT_FOUND
    assert "not found" in result.message


def test_timeout_preserves_partial_process_output(monkeypatch, source_file):
    monkeypatch.setattr("verilog_debugger.engines.compilation.shutil.which", lambda _: "iverilog")

    def timed_out(command, **kwargs):
        raise subprocess.TimeoutExpired(command, kwargs["timeout"], output=b"working", stderr=b"waiting")

    monkeypatch.setattr("verilog_debugger.engines.compilation.subprocess.run", timed_out)

    result = compile_verilog(source_file, timeout_seconds=2)

    assert result.status is CompilationStatus.TIMED_OUT
    assert result.stdout == "working"
    assert result.stderr == "waiting"
    assert "2-second timeout" in result.message


def test_invalid_top_module_is_rejected(source_file, monkeypatch):
    monkeypatch.setattr("verilog_debugger.engines.compilation.shutil.which", lambda _: "iverilog")

    result = compile_verilog(source_file, top_module="bad;name")

    assert result.status is CompilationStatus.INPUT_ERROR
    assert "Invalid top-level" in result.message


@pytest.mark.skipif(shutil.which("iverilog") is None, reason="Icarus Verilog is not installed")
def test_real_iverilog_compiles_valid_and_rejects_invalid_sources(tmp_path):
    valid_source = tmp_path / "valid design.v"
    valid_source.write_text(
        "module top; initial $display(\"compile passed\"); endmodule\n",
        encoding="utf-8",
    )
    valid = compile_verilog(valid_source, top_module="top")

    assert valid.succeeded
    assert valid.returncode == 0
    assert valid.output_file.is_file()

    invalid_source = tmp_path / "invalid.v"
    invalid_source.write_text("module top(\n", encoding="utf-8")
    invalid = compile_verilog(invalid_source)

    assert invalid.status is CompilationStatus.FAILED
    assert invalid.returncode != 0
    assert invalid.stderr
