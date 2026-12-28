"""Tests for VCD discovery, retention, validation, and download data."""

from __future__ import annotations

from verilog_debugger.ui.controller import waveform_download_data
from verilog_debugger.engines.compilation import CompilationResult, CompilationStatus
from verilog_debugger.engines.simulation import SimulationResult, SimulationStatus
from verilog_debugger.verification.models import (
    CaseOutcome,
    SourceFile,
    VerificationCase,
    WaveformArtifact,
)
from verilog_debugger.verification.runner import run_case
from verilog_debugger.verification.waveforms import collect_waveforms

_VALID_VCD = b"$date today $end\n$scope module tb $end\n$var wire 1 ! clk $end\n$upscope $end\n$enddefinitions $end\n#0\n0!\n"


def test_collects_multiple_existing_vcd_files_and_validates_their_content(tmp_path):
    (tmp_path / "first.vcd").write_bytes(_VALID_VCD)
    nested = tmp_path / "nested"
    nested.mkdir()
    (nested / "second.VCD").write_bytes(_VALID_VCD)

    artifacts, errors = collect_waveforms(tmp_path)

    assert {item.filename for item in artifacts} == {"first.vcd", "nested/second.VCD"}
    assert all(item.valid and item.content == _VALID_VCD for item in artifacts)
    assert errors == ()


def test_reported_missing_vcd_is_not_claimed_as_available(tmp_path):
    artifacts, errors = collect_waveforms(
        tmp_path,
        process_output="VCD info: dumpfile absent.vcd opened for output.",
    )

    assert artifacts == ()
    assert errors == ("VVP reported opening 'absent.vcd', but the VCD file is missing.",)


def test_empty_and_invalid_vcd_files_are_reported_but_not_downloadable(tmp_path):
    (tmp_path / "empty.vcd").write_bytes(b"")
    (tmp_path / "invalid.vcd").write_text("not a waveform", encoding="utf-8")

    artifacts, errors = collect_waveforms(tmp_path)

    by_name = {item.filename: item for item in artifacts}
    assert by_name["empty.vcd"].error == "The waveform file is empty."
    assert "valid VCD scope" in by_name["invalid.vcd"].error
    assert not by_name["empty.vcd"].valid and not by_name["invalid.vcd"].valid
    assert waveform_download_data(by_name["empty.vcd"]) is None
    assert waveform_download_data(by_name["invalid.vcd"]) is None
    assert errors == ()


def test_non_utf8_waveform_is_marked_invalid(tmp_path):
    (tmp_path / "binary.vcd").write_bytes(b"\xff\xfe\xfd")

    artifacts, _ = collect_waveforms(tmp_path)

    assert artifacts[0].error == "The waveform file is not valid UTF-8 text."


def test_download_data_uses_safe_basename_and_preserves_vcd_bytes():
    waveform = WaveformArtifact("nested/prng.vcd", _VALID_VCD, valid=True)

    download = waveform_download_data(waveform)

    assert download == ("prng.vcd", _VALID_VCD, "text/plain")


def test_download_data_rejects_unsafe_or_invalid_names():
    assert waveform_download_data(WaveformArtifact("../outside.vcd", _VALID_VCD, valid=True)) is None
    assert waveform_download_data(WaveformArtifact("nested\\outside.vcd", _VALID_VCD, valid=True)) is None


def test_collect_does_not_read_vcd_paths_outside_workspace(tmp_path):
    outside = tmp_path.parent / f"{tmp_path.name}-outside.vcd"
    outside.write_bytes(_VALID_VCD)
    try:
        artifacts, errors = collect_waveforms(
            tmp_path,
            process_output=f"VCD info: dumpfile {outside} opened for output.",
        )
    finally:
        outside.unlink()

    assert artifacts == ()
    assert errors and "outside the simulation workspace" in errors[0]


def test_runner_preserves_multiple_vcd_files_after_temporary_cleanup(monkeypatch):
    workspaces = []

    def compile_mock(paths, **kwargs):
        workspace = paths[0].parent
        workspaces.append(workspace)
        return CompilationResult(
            CompilationStatus.SUCCEEDED,
            tuple(paths),
            "tb",
            kwargs["output_file"],
            ("iverilog",),
            returncode=0,
        )

    def simulate_mock(artifact, **kwargs):
        workspace = artifact.parent
        (workspace / "prng.vcd").write_bytes(_VALID_VCD)
        (workspace / "empty.vcd").write_bytes(b"")
        return SimulationResult(
            SimulationStatus.SUCCEEDED,
            artifact,
            ("vvp", str(artifact)),
            returncode=0,
            stdout="VCD info: dumpfile prng.vcd opened for output.",
        )

    monkeypatch.setattr("verilog_debugger.verification.runner.compile_verilog", compile_mock)
    monkeypatch.setattr("verilog_debugger.verification.runner.run_simulation", simulate_mock)
    case = VerificationCase("wave", "waveform", (SourceFile("tb.v", "module tb; endmodule"),), "tb")

    result = run_case((SourceFile("dut.v", "module dut; endmodule"),), case)

    assert len(workspaces) == 1 and not workspaces[0].exists()
    by_name = {item.filename: item for item in result.waveforms}
    assert by_name["prng.vcd"].valid and by_name["prng.vcd"].content == _VALID_VCD
    assert by_name["empty.vcd"].error == "The waveform file is empty."
    assert result.outcome is CaseOutcome.COMPLETED_WITHOUT_EXPECTATIONS
