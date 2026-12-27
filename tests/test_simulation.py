"""Unit and Icarus integration tests for the simulation engine."""

import shutil
import subprocess
from pathlib import Path

import pytest

from verilog_debugger.engines import (
    CompilationStatus,
    SimulationErrorCategory,
    SimulationStatus,
    compile_verilog,
    run_simulation,
)


def _icarus_runtime_is_usable() -> bool:
    """Return whether both tools are present and vvp can start."""
    compiler = shutil.which("iverilog")
    runtime = shutil.which("vvp")
    if compiler is None or runtime is None:
        return False
    try:
        probe = subprocess.run(
            [runtime, "-V"],
            capture_output=True,
            text=True,
            check=False,
            timeout=5,
        )
    except (OSError, subprocess.SubprocessError):
        return False
    return probe.returncode == 0


@pytest.fixture
def simulation_file(tmp_path: Path) -> Path:
    artifact = tmp_path / "testbench.vvp"
    artifact.write_text("test artifact", encoding="utf-8")
    return artifact


def test_success_captures_process_result_and_uses_argument_list(
    monkeypatch, simulation_file
):
    monkeypatch.setattr("verilog_debugger.engines.simulation.shutil.which", lambda _: "vvp")
    calls = []

    def fake_run(command, **kwargs):
        calls.append((command, kwargs))
        return subprocess.CompletedProcess(command, 0, "TEST PASS", "runtime note")

    monkeypatch.setattr("verilog_debugger.engines.simulation.subprocess.run", fake_run)

    result = run_simulation(simulation_file)

    assert result.status is SimulationStatus.SUCCEEDED
    assert result.succeeded and result.success
    assert result.simulation_file == simulation_file.resolve()
    assert result.command == ("vvp", str(simulation_file.resolve()))
    assert result.returncode == 0
    assert result.stdout == "TEST PASS"
    assert result.stderr == "runtime note"
    assert result.duration_seconds is not None and result.duration_seconds >= 0
    assert not result.waveform_requested
    assert result.expected_waveform_path is None
    assert result.generated_waveform_path is None
    assert calls[0][1]["capture_output"] is True
    assert calls[0][1].get("shell", False) is False


def test_missing_simulation_artifact_returns_input_error(tmp_path, monkeypatch):
    monkeypatch.setattr(
        "verilog_debugger.engines.simulation.shutil.which",
        lambda _: pytest.fail("runtime lookup should not happen for missing input"),
    )

    result = run_simulation(tmp_path / "missing.vvp")

    assert result.status is SimulationStatus.INPUT_ERROR
    assert result.error_category is SimulationErrorCategory.INPUT
    assert result.returncode is None
    assert "not found" in result.message


def test_missing_vvp_runtime_is_reported(monkeypatch, simulation_file):
    monkeypatch.setattr("verilog_debugger.engines.simulation.shutil.which", lambda _: None)

    result = run_simulation(simulation_file, runtime="vvp")

    assert result.status is SimulationStatus.RUNTIME_NOT_FOUND
    assert result.error_category is SimulationErrorCategory.RUNTIME
    assert result.returncode is None
    assert result.command[0] == "vvp"
    assert "PATH" in result.message


def test_simulation_timeout_preserves_partial_output(monkeypatch, simulation_file):
    monkeypatch.setattr("verilog_debugger.engines.simulation.shutil.which", lambda _: "vvp")

    def timed_out(command, **kwargs):
        raise subprocess.TimeoutExpired(
            command,
            kwargs["timeout"],
            output=b"started",
            stderr=b"warning",
        )

    monkeypatch.setattr("verilog_debugger.engines.simulation.subprocess.run", timed_out)

    result = run_simulation(simulation_file, timeout_seconds=1.5)

    assert result.status is SimulationStatus.TIMED_OUT
    assert result.error_category is SimulationErrorCategory.TIMEOUT
    assert result.stdout == "started"
    assert result.stderr == "warning"
    assert result.returncode is None
    assert result.duration_seconds is not None
    assert "1.5-second timeout" in result.message


def test_nonzero_exit_is_a_simulation_failure(monkeypatch, simulation_file):
    monkeypatch.setattr("verilog_debugger.engines.simulation.shutil.which", lambda _: "vvp")
    monkeypatch.setattr(
        "verilog_debugger.engines.simulation.subprocess.run",
        lambda command, **kwargs: subprocess.CompletedProcess(
            command, 3, "partial output", "runtime error"
        ),
    )

    result = run_simulation(simulation_file)

    assert result.status is SimulationStatus.FAILED
    assert result.error_category is SimulationErrorCategory.RUNTIME
    assert result.returncode == 3
    assert result.stdout == "partial output"
    assert result.stderr == "runtime error"


def test_unexpected_runtime_error_is_returned(monkeypatch, simulation_file):
    monkeypatch.setattr("verilog_debugger.engines.simulation.shutil.which", lambda _: "vvp")
    monkeypatch.setattr(
        "verilog_debugger.engines.simulation.subprocess.run",
        lambda *args, **kwargs: (_ for _ in ()).throw(PermissionError("access denied")),
    )

    result = run_simulation(simulation_file)

    assert result.status is SimulationStatus.EXECUTION_ERROR
    assert result.error_category is SimulationErrorCategory.EXECUTION
    assert "access denied" in result.message


def test_waveform_is_reported_only_when_created(monkeypatch, simulation_file, tmp_path):
    monkeypatch.setattr("verilog_debugger.engines.simulation.shutil.which", lambda _: "vvp")
    waveform = tmp_path / "trace output.vcd"

    def fake_run(command, **kwargs):
        waveform.write_text("$date generated $end\n", encoding="utf-8")
        return subprocess.CompletedProcess(command, 0, "simulation done", "")

    monkeypatch.setattr("verilog_debugger.engines.simulation.subprocess.run", fake_run)

    result = run_simulation(simulation_file, waveform_file=waveform)

    assert result.status is SimulationStatus.SUCCEEDED
    assert result.waveform_requested
    assert result.waveform_generated
    assert result.expected_waveform_path == waveform.resolve()
    assert result.generated_waveform_path == waveform.resolve()


def test_requested_but_missing_waveform_is_not_reported_as_success(
    monkeypatch, simulation_file, tmp_path
):
    monkeypatch.setattr("verilog_debugger.engines.simulation.shutil.which", lambda _: "vvp")
    waveform = tmp_path / "missing.vcd"
    monkeypatch.setattr(
        "verilog_debugger.engines.simulation.subprocess.run",
        lambda command, **kwargs: subprocess.CompletedProcess(command, 0, "done", ""),
    )

    result = run_simulation(
        simulation_file,
        generate_waveform=True,
        waveform_file=waveform,
    )

    assert result.status is SimulationStatus.WAVEFORM_NOT_GENERATED
    assert not result.success
    assert result.error_category is SimulationErrorCategory.WAVEFORM
    assert result.returncode == 0
    assert result.waveform_requested
    assert not result.waveform_generated
    assert result.expected_waveform_path == waveform.resolve()
    assert result.generated_waveform_path is None
    assert "not created or updated" in result.message


def test_unchanged_existing_waveform_is_not_claimed_as_generated(
    monkeypatch, simulation_file, tmp_path
):
    monkeypatch.setattr("verilog_debugger.engines.simulation.shutil.which", lambda _: "vvp")
    waveform = tmp_path / "stale.vcd"
    waveform.write_text("old trace", encoding="utf-8")
    monkeypatch.setattr(
        "verilog_debugger.engines.simulation.subprocess.run",
        lambda command, **kwargs: subprocess.CompletedProcess(command, 0, "done", ""),
    )

    result = run_simulation(simulation_file, waveform_file=waveform)

    assert result.status is SimulationStatus.WAVEFORM_NOT_GENERATED
    assert result.expected_waveform_path == waveform.resolve()
    assert result.generated_waveform_path is None



@pytest.mark.skipif(
    not _icarus_runtime_is_usable(),
    reason="Icarus Verilog compiler and operational vvp runtime are required",
)
def test_real_testbench_simulation_captures_output(tmp_path):
    testbench = tmp_path / "console_tb.v"
    testbench.write_text(
        'module console_tb; initial begin $display("SIMULATION_PASS"); $finish; end endmodule\n',
        encoding="utf-8",
    )
    compiled = compile_verilog(testbench, top_module="console_tb")
    assert compiled.status is CompilationStatus.SUCCEEDED

    result = run_simulation(compiled.output_file, working_directory=tmp_path)

    assert result.status is SimulationStatus.SUCCEEDED
    assert result.returncode == 0
    assert "SIMULATION_PASS" in result.stdout


@pytest.mark.skipif(
    not _icarus_runtime_is_usable(),
    reason="Icarus Verilog compiler and operational vvp runtime are required",
)
def test_real_testbench_generates_and_reports_vcd(tmp_path):
    testbench = tmp_path / "wave_tb.v"
    testbench.write_text(
        'module wave_tb; reg clk; initial begin '
        '$dumpfile("trace.vcd"); $dumpvars(0, wave_tb); '
        'clk = 0; #5 clk = 1; #5 $finish; end endmodule\n',
        encoding="utf-8",
    )
    compiled = compile_verilog(testbench, top_module="wave_tb")
    assert compiled.status is CompilationStatus.SUCCEEDED

    result = run_simulation(
        compiled.output_file,
        working_directory=tmp_path,
        generate_waveform=True,
        waveform_file="trace.vcd",
    )

    assert result.status is SimulationStatus.SUCCEEDED
    assert result.waveform_generated
    assert result.generated_waveform_path == (tmp_path / "trace.vcd").resolve()
    assert result.generated_waveform_path.is_file()
    assert "$dumpfile" not in result.stdout
