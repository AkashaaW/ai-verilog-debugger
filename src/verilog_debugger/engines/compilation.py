"""Icarus Verilog compilation support."""

from __future__ import annotations

import re
import shutil
import subprocess
from dataclasses import dataclass
from enum import Enum
from pathlib import Path
from typing import Sequence


class CompilationStatus(str, Enum):
    """Outcome categories for a compilation attempt."""

    SUCCEEDED = "succeeded"
    FAILED = "failed"
    INPUT_ERROR = "input_error"
    TOOL_NOT_FOUND = "tool_not_found"
    TIMED_OUT = "timed_out"


@dataclass(frozen=True)
class CompilationResult:
    """Captured outcome and process evidence from an Icarus compile attempt."""

    status: CompilationStatus
    source_files: tuple[Path, ...]
    output_file: Path | None
    command: tuple[str, ...]
    stdout: str = ""
    stderr: str = ""
    returncode: int | None = None
    message: str | None = None

    @property
    def succeeded(self) -> bool:
        """Whether Icarus exited successfully."""
        return self.status is CompilationStatus.SUCCEEDED


_MODULE_NAME = re.compile(r"^[A-Za-z_][A-Za-z0-9_$]*$")


def _as_text(value: str | bytes | None) -> str:
    if value is None:
        return ""
    if isinstance(value, bytes):
        return value.decode(errors="replace")
    return value


def compile_verilog(
    source_files: str | Path | Sequence[str | Path],
    *,
    output_file: str | Path | None = None,
    top_module: str | None = None,
    timeout_seconds: float = 30.0,
    compiler: str = "iverilog",
) -> CompilationResult:
    """Compile Verilog source files with Icarus Verilog.

    The output defaults to a ``.vvp`` file beside the first source file. No
    shell is used, so paths containing spaces are passed to Icarus safely.
    All expected input and process failures are represented in the result.
    """
    if isinstance(source_files, (str, Path)):
        sources = (Path(source_files),)
    else:
        sources = tuple(Path(source) for source in source_files)

    target = Path(output_file) if output_file is not None else None
    if not sources:
        return CompilationResult(
            status=CompilationStatus.INPUT_ERROR,
            source_files=sources,
            output_file=target,
            command=(),
            message="At least one Verilog source file is required.",
        )

    missing_sources = tuple(source for source in sources if not source.is_file())
    if missing_sources:
        missing = ", ".join(str(source) for source in missing_sources)
        return CompilationResult(
            status=CompilationStatus.INPUT_ERROR,
            source_files=sources,
            output_file=target,
            command=(),
            message=f"Source file(s) not found: {missing}",
        )

    if top_module is not None and not _MODULE_NAME.fullmatch(top_module):
        return CompilationResult(
            status=CompilationStatus.INPUT_ERROR,
            source_files=sources,
            output_file=target,
            command=(),
            message=f"Invalid top-level module name: {top_module!r}.",
        )

    if timeout_seconds <= 0:
        return CompilationResult(
            status=CompilationStatus.INPUT_ERROR,
            source_files=sources,
            output_file=target,
            command=(),
            message="timeout_seconds must be greater than zero.",
        )

    if target is None:
        target = sources[0].with_suffix(".vvp")

    executable = shutil.which(compiler)
    if executable is None:
        return CompilationResult(
            status=CompilationStatus.TOOL_NOT_FOUND,
            source_files=sources,
            output_file=target,
            command=(),
            message=(
                f"Icarus Verilog compiler {compiler!r} was not found. "
                "Install Icarus Verilog and ensure iverilog is on PATH."
            ),
        )

    command = [executable, "-o", str(target)]
    if top_module is not None:
        command.extend(("-s", top_module))
    command.extend(str(source) for source in sources)
    command_tuple = tuple(command)

    try:
        completed = subprocess.run(
            command,
            capture_output=True,
            text=True,
            check=False,
            timeout=timeout_seconds,
        )
    except FileNotFoundError:
        # The executable can disappear between PATH lookup and process start.
        return CompilationResult(
            status=CompilationStatus.TOOL_NOT_FOUND,
            source_files=sources,
            output_file=target,
            command=command_tuple,
            message=f"Icarus Verilog compiler {compiler!r} could not be started.",
        )
    except subprocess.TimeoutExpired as exc:
        return CompilationResult(
            status=CompilationStatus.TIMED_OUT,
            source_files=sources,
            output_file=target,
            command=command_tuple,
            stdout=_as_text(exc.stdout),
            stderr=_as_text(exc.stderr),
            message=f"Compilation exceeded the {timeout_seconds:g}-second timeout.",
        )

    status = (
        CompilationStatus.SUCCEEDED
        if completed.returncode == 0
        else CompilationStatus.FAILED
    )
    return CompilationResult(
        status=status,
        source_files=sources,
        output_file=target,
        command=command_tuple,
        stdout=completed.stdout,
        stderr=completed.stderr,
        returncode=completed.returncode,
    )
