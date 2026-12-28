"""Tests for safe conversion of browser uploads into backend source models."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
import shutil

import pytest

from verilog_debugger.engines.compilation import CompilationResult, CompilationStatus
from verilog_debugger.engines.simulation import SimulationResult, SimulationStatus
from verilog_debugger.ui.controller import (
    UploadValidationError,
    compile_uploaded_sources,
    uploaded_files_to_sources,
    validate_upload_groups,
    verify_uploaded_sources,
)
from verilog_debugger.verification.models import (
    CaseOutcome,
    CaseResult,
    ExpectationOrigin,
    SourceFile,
    VerificationCase,
)


@dataclass
class FakeUpload:
    name: str
    data: bytes

    def getvalue(self) -> bytes:
        return self.data


def test_converts_multiple_hdl_uploads_to_source_models_without_paths():
    uploads = (
        FakeUpload("counter.v", b"module counter; endmodule"),
        FakeUpload("counter_tb.SV", b"module counter_tb; endmodule"),
        FakeUpload("counter_defs.vh", b"`define WIDTH 8"),
    )

    sources = uploaded_files_to_sources(uploads)

    assert sources == (
        SourceFile("counter.v", "module counter; endmodule"),
        SourceFile("counter_tb.SV", "module counter_tb; endmodule"),
        SourceFile("counter_defs.vh", "`define WIDTH 8"),
    )


@pytest.mark.parametrize("name", ["../../evil.v", "..\\evil.v", "C:evil.v", "C:\\temp\\evil.v"])
def test_rejects_upload_names_with_path_components(name):
    with pytest.raises(UploadValidationError, match="plain filename"):
        uploaded_files_to_sources((FakeUpload(name, b"module safe; endmodule"),))


def test_rejects_unsupported_extension():
    with pytest.raises(UploadValidationError, match="Unsupported file extension"):
        uploaded_files_to_sources((FakeUpload("vectors.txt", b"01 10"),))


def test_rejects_duplicate_filenames_case_insensitively():
    with pytest.raises(UploadValidationError, match="Duplicate upload filename"):
        uploaded_files_to_sources(
            (FakeUpload("DUT.v", b"module dut; endmodule"), FakeUpload("dut.V", b"module dut2; endmodule"))
        )


def test_reports_utf8_decode_errors():
    with pytest.raises(UploadValidationError, match="not valid UTF-8"):
        uploaded_files_to_sources((FakeUpload("dut.v", b"module \xff; endmodule"),))


@pytest.mark.parametrize("data", [b"", b" \r\n\t "])
def test_rejects_empty_or_whitespace_only_uploads(data):
    with pytest.raises(UploadValidationError, match="empty|no source text"):
        uploaded_files_to_sources((FakeUpload("dut.v", data),))


def test_accepts_utf8_bom_and_empty_selection():
    assert uploaded_files_to_sources(None) == ()
    source, = uploaded_files_to_sources((FakeUpload("dut.v", b"\xef\xbb\xbfmodule dut; endmodule"),))
    assert source.content == "module dut; endmodule"


def test_validates_filename_collisions_across_separate_upload_groups():
    design = (SourceFile("common.v", "module design; endmodule"),)
    testbench = (SourceFile("COMMON.V", "module tb; endmodule"),)

    errors = validate_upload_groups(design, testbench)

    assert errors and ("common.v" in errors[0] or "COMMON.V" in errors[0])


def test_compile_controller_reuses_engine_in_temporary_workspace_and_reports_progress(monkeypatch):
    sources = (SourceFile("one.v", "module one; endmodule"), SourceFile("two.sv", "module two; endmodule"))
    observed = {}
    progress = []

    def fake_compile(paths, **kwargs):
        observed["paths"] = paths
        observed["kwargs"] = kwargs
        assert all(path.is_file() for path in paths)
        return CompilationResult(
            CompilationStatus.SUCCEEDED,
            tuple(paths),
            kwargs["top_module"],
            kwargs["output_file"],
            ("iverilog",),
            returncode=0,
        )

    monkeypatch.setattr("verilog_debugger.ui.controller.compile_verilog", fake_compile)
    result = compile_uploaded_sources(
        sources,
        top_module=" top ",
        timeout_seconds=4,
        progress_callback=progress.append,
    )

    assert result.succeeded
    assert tuple(path.name for path in observed["paths"]) == ("one.v", "two.sv")
    assert observed["kwargs"]["top_module"] == "top"
    assert observed["kwargs"]["timeout_seconds"] == 4
    assert observed["kwargs"]["output_file"].parent == observed["paths"][0].parent
    assert not observed["paths"][0].parent.exists()
    assert progress == ["compilation_started", "compilation_finished"]


def test_design_only_compile_passes_design_top_and_never_a_testbench_top(monkeypatch):
    observed = {}

    def fake_compile(paths, **kwargs):
        observed["filenames"] = tuple(path.name for path in paths)
        observed["top_module"] = kwargs["top_module"]
        return CompilationResult(
            CompilationStatus.SUCCEEDED,
            tuple(paths),
            kwargs["top_module"],
            kwargs["output_file"],
            ("iverilog", "-s", kwargs["top_module"]),
            returncode=0,
        )

    monkeypatch.setattr("verilog_debugger.ui.controller.compile_verilog", fake_compile)
    design = (SourceFile("prng.v", "module prng; endmodule"),)

    result = compile_uploaded_sources(design, top_module="prng")

    assert result.succeeded
    assert observed == {"filenames": ("prng.v",), "top_module": "prng"}
    assert "tb_prng.v" not in observed["filenames"]


def test_compile_controller_preserves_missing_tool_result(monkeypatch):
    expected = CompilationResult(
        CompilationStatus.TOOL_NOT_FOUND,
        (Path("dut.v"),),
        None,
        Path("out.vvp"),
        ("iverilog",),
        message="Icarus not found",
    )
    monkeypatch.setattr("verilog_debugger.ui.controller.compile_verilog", lambda *args, **kwargs: expected)

    result = compile_uploaded_sources((SourceFile("dut.v", "module dut; endmodule"),))

    assert result is expected
    assert result.status is CompilationStatus.TOOL_NOT_FOUND


def test_compile_controller_rejects_invalid_sources_before_calling_engine(monkeypatch):
    monkeypatch.setattr("verilog_debugger.ui.controller.compile_verilog", lambda *a, **k: pytest.fail("engine must not run"))

    with pytest.raises(UploadValidationError, match="filename"):
        compile_uploaded_sources((SourceFile("source.txt", "not HDL"),))


def test_verify_controller_builds_user_expectations_and_delegates_to_runner(monkeypatch):
    observed = {}

    def fake_run_case(design_sources, case, *, progress_callback=None):
        observed["design"] = design_sources
        observed["case"] = case
        observed["callback"] = progress_callback
        return CaseResult(case, CaseOutcome.EXPECTATIONS_SATISFIED)

    monkeypatch.setattr("verilog_debugger.ui.controller.run_case", fake_run_case)
    design = (SourceFile("dut.v", "module dut; endmodule"),)
    benches = (SourceFile("dut_tb.v", "module dut_tb; endmodule"),)
    progress = lambda stage: None

    result = verify_uploaded_sources(
        design,
        benches,
        top_module="tb_prng",
        timeout_seconds=9,
        expected_lines=("PASS",),
        expected_markers=("DONE",),
        progress_callback=progress,
    )

    assert result.outcome is CaseOutcome.EXPECTATIONS_SATISFIED
    assert observed["design"] == design
    case = observed["case"]
    assert isinstance(case, VerificationCase)
    assert case.testbench_sources == benches
    assert case.top_module == "tb_prng" and case.timeout_seconds == 9
    assert case.expected.origin is ExpectationOrigin.USER_PROVIDED
    assert case.expected.lines == ("PASS",) and case.expected.markers == ("DONE",)
    assert observed["callback"] is progress


def test_verify_controller_rejects_missing_inputs_before_runner(monkeypatch):
    monkeypatch.setattr("verilog_debugger.ui.controller.run_case", lambda *a, **k: pytest.fail("runner must not run"))

    with pytest.raises(UploadValidationError, match="source file is required"):
        verify_uploaded_sources((SourceFile("dut.v", "module dut; endmodule"),), (), top_module="dut_tb")

    with pytest.raises(UploadValidationError, match="top-level"):
        verify_uploaded_sources(
            (SourceFile("dut.v", "module dut; endmodule"),),
            (SourceFile("tb.v", "module tb; endmodule"),),
            top_module=" ",
        )


def test_verify_controller_reports_missing_vvp_without_claiming_simulation(monkeypatch):
    monkeypatch.setattr(
        "verilog_debugger.verification.runner.compile_verilog",
        lambda paths, **kwargs: CompilationResult(
            CompilationStatus.SUCCEEDED,
            tuple(paths),
            kwargs["top_module"],
            kwargs["output_file"],
            ("iverilog",),
            returncode=0,
        ),
    )
    monkeypatch.setattr(
        "verilog_debugger.verification.runner.run_simulation",
        lambda artifact, **kwargs: SimulationResult(
            SimulationStatus.RUNTIME_NOT_FOUND,
            artifact,
            ("vvp", str(artifact)),
            message="vvp not found",
        ),
    )

    result = verify_uploaded_sources(
        (SourceFile("dut.v", "module dut; endmodule"),),
        (SourceFile("tb.v", "module tb; endmodule"),),
        top_module="tb",
    )

    assert result.compilation.status is CompilationStatus.SUCCEEDED
    assert result.outcome is CaseOutcome.SIMULATION_FAILED
    assert result.simulation.status is SimulationStatus.RUNTIME_NOT_FOUND
    assert not result.executed


def test_custom_tb_prng_module_reaches_icarus_top_module_option(monkeypatch):
    observed = {}

    def compile_mock(paths, **kwargs):
        observed["top_module"] = kwargs["top_module"]
        return CompilationResult(
            CompilationStatus.SUCCEEDED,
            tuple(paths),
            kwargs["top_module"],
            kwargs["output_file"],
            ("iverilog", "-s", kwargs["top_module"]),
            returncode=0,
        )

    monkeypatch.setattr("verilog_debugger.verification.runner.compile_verilog", compile_mock)
    monkeypatch.setattr(
        "verilog_debugger.verification.runner.run_simulation",
        lambda artifact, **kwargs: SimulationResult(
            SimulationStatus.SUCCEEDED,
            artifact,
            ("vvp", str(artifact)),
            returncode=0,
            stdout="PRNG_PASS\n",
        ),
    )

    result = verify_uploaded_sources(
        (SourceFile("prng.v", "module prng; endmodule"),),
        (SourceFile("tb_prng.v", "module tb_prng; endmodule"),),
        top_module="tb_prng",
        expected_markers=("PRNG_PASS",),
    )

    assert observed["top_module"] == "tb_prng"
    assert result.compilation.top_module == "tb_prng"
    assert result.outcome is CaseOutcome.EXPECTATIONS_SATISFIED


@pytest.mark.skipif(
    shutil.which("iverilog") is None or shutil.which("vvp") is None,
    reason="Icarus Verilog and vvp are required for this integration test",
)
def test_prng_fixture_runs_with_tb_prng_as_the_selected_top_module():
    fixture_directory = Path(__file__).parent / "fixtures"
    design = (SourceFile("prng.v", (fixture_directory / "prng.v").read_text(encoding="utf-8")),)
    testbench = (SourceFile("tb_prng.v", (fixture_directory / "tb_prng.v").read_text(encoding="utf-8")),)

    compilation = compile_uploaded_sources(design, top_module="prng")
    result = verify_uploaded_sources(design, testbench, top_module="tb_prng")

    assert compilation.top_module == "prng"
    assert compilation.succeeded
    assert result.compilation.top_module == "tb_prng"
    assert result.compilation.succeeded
    assert result.simulation.succeeded
    assert result.simulation.stdout.count("q =") == 15
    assert len(result.waveforms) == 1
    assert result.waveforms[0].filename == "prng.vcd"
    assert result.waveforms[0].valid and result.waveforms[0].size_bytes > 0
    assert result.outcome is CaseOutcome.COMPLETED_WITHOUT_EXPECTATIONS
