"""Discover and preserve VCD files produced inside a simulation workspace."""

from __future__ import annotations

import re
from pathlib import Path

from verilog_debugger.verification.models import WaveformArtifact

_OPENED_DUMPFILE = re.compile(
    r"dumpfile\s+(?P<filename>.+?\.vcd)\s+opened\s+for\s+output",
    re.IGNORECASE,
)
_SCOPE_HEADER = re.compile(r"(?m)^\s*\$scope\s+", re.IGNORECASE)
_END_DEFINITIONS = re.compile(r"\$enddefinitions\s+\$end\b", re.IGNORECASE)


def _validate_vcd(content: bytes) -> str | None:
    """Return a displayable validation problem, or ``None`` for VCD text."""
    if not content.strip():
        return "The waveform file is empty."
    try:
        text = content.decode("utf-8-sig")
    except UnicodeDecodeError:
        return "The waveform file is not valid UTF-8 text."
    if not _SCOPE_HEADER.search(text) or not _END_DEFINITIONS.search(text):
        return "The file does not contain a valid VCD scope and enddefinitions header."
    return None


def _workspace_filename(workspace: Path, candidate: Path) -> str | None:
    """Return a portable relative name only for files contained in workspace."""
    try:
        return candidate.resolve().relative_to(workspace.resolve()).as_posix()
    except (OSError, RuntimeError, ValueError):
        return None


def collect_waveforms(
    workspace: str | Path,
    *,
    process_output: str = "",
) -> tuple[tuple[WaveformArtifact, ...], tuple[str, ...]]:
    """Read existing VCD files before cleanup and report missing logged files.

    Discovery is limited to the isolated workspace. A dump path outside that
    root is never opened or copied. Invalid files remain visible as metadata,
    but callers can withhold their download button.
    """
    root = Path(workspace).resolve()
    artifacts: list[WaveformArtifact] = []
    errors: list[str] = []
    found_names: set[str] = set()

    try:
        candidates = tuple(path for path in root.rglob("*") if path.suffix.casefold() == ".vcd")
    except OSError as exc:
        return (), (f"Could not inspect the simulation workspace for VCD files: {exc}",)

    for path in candidates:
        filename = _workspace_filename(root, path)
        if filename is None:
            errors.append(f"Ignored waveform path outside the simulation workspace: {path.name}.")
            continue
        if not path.is_file():
            errors.append(f"VCD path {filename!r} was reported but is not a file.")
            continue
        found_names.add(filename.casefold())
        try:
            content = path.read_bytes()
        except OSError as exc:
            errors.append(f"Could not read VCD file {filename!r}: {exc}")
            continue
        validation_error = _validate_vcd(content)
        artifacts.append(
            WaveformArtifact(
                filename=filename,
                content=content,
                valid=validation_error is None,
                error=validation_error,
            )
        )

    for match in _OPENED_DUMPFILE.finditer(process_output):
        reported = match.group("filename").strip().strip("\"'")
        reported_path = Path(reported)
        resolved = (root / reported_path).resolve() if not reported_path.is_absolute() else reported_path.resolve()
        relative_name = _workspace_filename(root, resolved)
        if relative_name is None:
            errors.append(
                f"VVP reported a VCD outside the simulation workspace ({reported!r}); it was not accessed."
            )
        elif relative_name.casefold() not in found_names:
            errors.append(f"VVP reported opening {relative_name!r}, but the VCD file is missing.")

    return tuple(artifacts), tuple(errors)
