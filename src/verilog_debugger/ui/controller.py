"""Validate Streamlit uploads and convert them to backend source models."""

from __future__ import annotations

from collections.abc import Callable, Iterable
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Protocol

from verilog_debugger.engines import CompilationResult, compile_verilog
from verilog_debugger.verification.models import (
    CaseOrigin,
    CaseResult,
    ExpectationOrigin,
    ExpectedOutcome,
    SourceFile,
    VerificationCase,
    WaveformArtifact,
)
from verilog_debugger.verification.runner import run_case
from verilog_debugger.verification.validation import validate_sources

_ALLOWED_EXTENSIONS = {".v", ".sv", ".vh", ".svh"}


class UploadedFileLike(Protocol):
    """Small interface implemented by Streamlit UploadedFile values."""

    name: str

    def getvalue(self) -> bytes:
        """Return the upload's bytes without moving its stream position."""


class UploadValidationError(ValueError):
    """All validation errors found while converting one upload group."""

    def __init__(self, errors: tuple[str, ...]) -> None:
        super().__init__("; ".join(errors))
        self.errors = errors


def waveform_download_data(
    waveform: WaveformArtifact,
) -> tuple[str, bytes, str] | None:
    """Return safe Streamlit download arguments only for a valid nonempty VCD."""
    if not waveform.valid or not waveform.content:
        return None
    components = waveform.filename.split("/")
    if any(component in ("", ".", "..") for component in components) or "\\" in waveform.filename:
        return None
    filename = components[-1]
    return filename, waveform.content, "text/plain"


def compile_uploaded_sources(
    sources: tuple[SourceFile, ...],
    *,
    top_module: str | None = None,
    timeout_seconds: float = 30.0,
    progress_callback: Callable[[str], None] | None = None,
) -> CompilationResult:
    """Compile validated uploaded text with the existing engine in a temp dir."""
    errors = validate_sources(sources, label="design")
    if errors:
        raise UploadValidationError(errors)

    try:
        with TemporaryDirectory(prefix="verilog-ui-compile-") as temporary:
            workspace = Path(temporary)
            paths: list[Path] = []
            for source in sources:
                path = workspace / source.filename
                path.write_text(source.content, encoding="utf-8")
                paths.append(path)
            if progress_callback is not None:
                progress_callback("compilation_started")
            selected_top_module = (
                top_module.strip()
                if isinstance(top_module, str) and top_module.strip()
                else None
            )
            result = compile_verilog(
                tuple(paths),
                output_file=workspace / "design.vvp",
                top_module=selected_top_module,
                timeout_seconds=timeout_seconds,
            )
            if progress_callback is not None:
                progress_callback("compilation_finished")
            return result
    except OSError as exc:
        raise UploadValidationError((f"Could not prepare temporary compile inputs: {exc}",)) from exc


def verify_uploaded_sources(
    design_sources: tuple[SourceFile, ...],
    testbench_sources: tuple[SourceFile, ...],
    *,
    top_module: str,
    timeout_seconds: float = 30.0,
    expected_lines: tuple[str, ...] = (),
    expected_markers: tuple[str, ...] = (),
    progress_callback: Callable[[str], None] | None = None,
) -> CaseResult:
    """Create one user-authored case and delegate execution to ``run_case``."""
    errors = validate_sources(design_sources, label="design")
    errors += validate_sources(testbench_sources, label="testbench")
    errors += validate_upload_groups(design_sources, testbench_sources)
    if errors:
        raise UploadValidationError(errors)
    if not isinstance(top_module, str) or not top_module.strip():
        raise UploadValidationError(("A top-level testbench module name is required.",))

    expected = None
    if expected_lines or expected_markers:
        expected = ExpectedOutcome(
            origin=ExpectationOrigin.USER_PROVIDED,
            lines=expected_lines,
            markers=expected_markers,
        )
    case = VerificationCase(
        case_id="streamlit-uploaded-case",
        name="Uploaded testbench",
        testbench_sources=testbench_sources,
        top_module=top_module.strip(),
        origin=CaseOrigin.USER,
        expected=expected,
        timeout_seconds=timeout_seconds,
    )
    return run_case(design_sources, case, progress_callback=progress_callback)


def uploaded_files_to_sources(
    uploaded_files: Iterable[UploadedFileLike] | None,
) -> tuple[SourceFile, ...]:
    """Decode and validate uploaded HDL files without treating names as paths.

    Uploaded names are retained only as flat filenames in ``SourceFile``. Path
    separators, drive prefixes, and unsupported extensions are rejected before
    the values can reach a backend workspace.
    """
    if uploaded_files is None:
        return ()

    sources: list[SourceFile] = []
    errors: list[str] = []
    seen: set[str] = set()
    for uploaded in uploaded_files:
        name = getattr(uploaded, "name", None)
        if not isinstance(name, str) or not name:
            errors.append("Every upload must have a filename.")
            continue
        if "/" in name or "\\" in name or ":" in name or "\x00" in name:
            errors.append(f"Upload name {name!r} must be a plain filename without path components.")
            continue

        folded_name = name.casefold()
        if folded_name in seen:
            errors.append(f"Duplicate upload filename: {name}.")
            continue
        seen.add(folded_name)

        extension = "." + name.rsplit(".", 1)[-1].casefold() if "." in name else ""
        if extension not in _ALLOWED_EXTENSIONS:
            errors.append(
                f"Unsupported file extension for {name!r}; use .v, .sv, .vh, or .svh."
            )
            continue

        try:
            raw = uploaded.getvalue()
        except (AttributeError, OSError, ValueError) as exc:
            errors.append(f"Could not read uploaded file {name!r}: {exc}")
            continue
        if not isinstance(raw, bytes):
            errors.append(f"Uploaded file {name!r} did not provide byte content.")
            continue
        if not raw:
            errors.append(f"Uploaded file {name!r} is empty.")
            continue
        try:
            content = raw.decode("utf-8-sig")
        except UnicodeDecodeError:
            errors.append(f"Uploaded file {name!r} is not valid UTF-8 text.")
            continue
        if not content.strip():
            errors.append(f"Uploaded file {name!r} contains no source text.")
            continue
        sources.append(SourceFile(filename=name, content=content))

    validation_errors = validate_sources(tuple(sources), label="upload") if sources else ()
    errors.extend(validation_errors)
    if errors:
        raise UploadValidationError(tuple(errors))
    return tuple(sources)


def validate_upload_groups(
    design_sources: tuple[SourceFile, ...],
    testbench_sources: tuple[SourceFile, ...],
) -> tuple[str, ...]:
    """Reject filename collisions across the separately uploaded groups."""
    design_names = {source.filename.casefold() for source in design_sources}
    collisions = tuple(
        source.filename
        for source in testbench_sources
        if source.filename.casefold() in design_names
    )
    if not collisions:
        return ()
    return (
        "Filenames must be unique across design and testbench uploads: "
        + ", ".join(collisions)
        + ".",
    )
