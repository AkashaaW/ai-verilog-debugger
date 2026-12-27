"""Icarus Verilog compilation support."""

from __future__ import annotations

import math
import re
import shutil
import subprocess
import time
from dataclasses import dataclass
from enum import Enum
from pathlib import Path
from typing import Sequence


class CompilationStatus(str, Enum):
    """Outcome of one compilation attempt."""

    SUCCEEDED = "succeeded"
    FAILED = "failed"
    INPUT_ERROR = "input_error"
    TOOL_NOT_FOUND = "tool_not_found"
    TIMED_OUT = "timed_out"
    EXECUTION_ERROR = "execution_error"


class CompilationErrorCategory(str, Enum):
    """Category for a compilation or process failure."""

    INPUT = "input"
    COMPILER = "compiler"
    TOOL_UNAVAILABLE = "tool_unavailable"
    TIMEOUT = "timeout"
    EXECUTION = "execution"


@dataclass(frozen=True)
class CompilationResult:
    """Structured outcome and process evidence from an Icarus compile attempt."""

    status: CompilationStatus
    source_files: tuple[Path, ...]
    top_module: str | None
    output_file: Path | None
    command: tuple[str, ...]
    returncode: int | None = None
    stdout: str = ""
    stderr: str = ""
    duration_seconds: float | None = None
    error_category: CompilationErrorCategory | None = None
    message: str | None = None

    @property
    def succeeded(self) -> bool:
        """Whether Icarus exited successfully."""
        return self.status is CompilationStatus.SUCCEEDED

    @property
    def success(self) -> bool:
        """Boolean success alias for callers that prefer a noun."""
        return self.succeeded


_MODULE_NAME = re.compile(r"^[A-Za-z_][A-Za-z0-9_$]*$")


def _as_text(value: str | bytes | None) -> str:
    """Normalize subprocess output, including bytes from timeout exceptions."""
    if value is None:
        return ""
    if isinstance(value, bytes):
        return value.decode("utf-8", errors="replace")
    return value


def _error_result(
    *,
    status: CompilationStatus,
    sources: tuple[Path, ...],
    top_module: str | None,
    output_file: Path | None,
    command: tuple[str, ...],
    category: CompilationErrorCategory,
    message: str,
    stdout: str = "",
    stderr: str = "",
    duration_seconds: float | None = None,
) -> CompilationResult:
    """Build a consistent result for a failure before or during execution."""
    return CompilationResult(
        status=status,
        source_files=sources,
        top_module=top_module,
        output_file=output_file,
        command=command,
        stdout=stdout,
        stderr=stderr,
        duration_seconds=duration_seconds,
        error_category=category,
        message=message,
    )


def compile_verilog(
    source_files: str | Path | Sequence[str | Path],
    *,
    output_file: str | Path | None = None,
    top_module: str | None = None,
    timeout_seconds: float = 30.0,
    compiler: str = "iverilog",
) -> CompilationResult:
    """Compile one or more Verilog files with Icarus Verilog.

    ``-s`` selects an optional top-level module. The default output is a
    ``.vvp`` file beside the first source file. Arguments are passed as a list
    and no shell is invoked, which also supports paths containing spaces.

    Input, compiler, timeout, and process-launch failures are returned as
    structured results instead of being raised to the caller.
    """
    try:
        if isinstance(source_files, (str, Path)):
            sources = (Path(source_files),)
        else:
            sources = tuple(Path(source) for source in source_files)
        target = Path(output_file) if output_file is not None else None
    except (TypeError, ValueError, OSError) as exc:
        return _error_result(
            status=CompilationStatus.INPUT_ERROR,
            sources=(),
            top_module=top_module,
            output_file=None,
            command=(),
            category=CompilationErrorCategory.INPUT,
            message=f"Invalid source or output path: {exc}",
        )

    if not sources:
        return _error_result(
            status=CompilationStatus.INPUT_ERROR,
            sources=sources,
            top_module=top_module,
            output_file=target,
            command=(),
            category=CompilationErrorCategory.INPUT,
            message="At least one Verilog source file is required.",
        )

    if target is None:
        target = sources[0].with_suffix(".vvp")

    if top_module is not None and not _MODULE_NAME.fullmatch(top_module):
        return _error_result(
            status=CompilationStatus.INPUT_ERROR,
            sources=sources,
            top_module=top_module,
            output_file=target,
            command=(),
            category=CompilationErrorCategory.INPUT,
            message=f"Invalid top-level module name: {top_module!r}.",
        )

    if (
        not isinstance(timeout_seconds, (int, float))
        or not math.isfinite(timeout_seconds)
        or timeout_seconds <= 0
    ):
        return _error_result(
            status=CompilationStatus.INPUT_ERROR,
            sources=sources,
            top_module=top_module,
            output_file=target,
            command=(),
            category=CompilationErrorCategory.INPUT,
            message="timeout_seconds must be a finite number greater than zero.",
        )

    missing_sources = tuple(source for source in sources if not source.is_file())
    if missing_sources:
        missing = ", ".join(str(source) for source in missing_sources)
        return _error_result(
            status=CompilationStatus.INPUT_ERROR,
            sources=sources,
            top_module=top_module,
            output_file=target,
            command=(),
            category=CompilationErrorCategory.INPUT,
            message=f"Source file(s) not found: {missing}",
        )

    resolved_compiler = shutil.which(compiler)
    command = [resolved_compiler or compiler, "-o", str(target)]
    if top_module is not None:
        command.extend(("-s", top_module))
    command.extend(str(source) for source in sources)
    command_tuple = tuple(command)

    if resolved_compiler is None:
        return _error_result(
            status=CompilationStatus.TOOL_NOT_FOUND,
            sources=sources,
            top_module=top_module,
            output_file=target,
            command=command_tuple,
            category=CompilationErrorCategory.TOOL_UNAVAILABLE,
            message=(
                f"Icarus Verilog compiler {compiler!r} was not found. "
                "Install Icarus Verilog and ensure iverilog is on PATH."
            ),
        )

    started_at = time.perf_counter()
    try:
        completed = subprocess.run(
            command,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            check=False,
            timeout=timeout_seconds,
        )
    except subprocess.TimeoutExpired as exc:
        duration = time.perf_counter() - started_at
        return _error_result(
            status=CompilationStatus.TIMED_OUT,
            sources=sources,
            top_module=top_module,
            output_file=target,
            command=command_tuple,
            category=CompilationErrorCategory.TIMEOUT,
            message=f"Compilation exceeded the {timeout_seconds:g}-second timeout.",
            stdout=_as_text(exc.stdout),
            stderr=_as_text(exc.stderr),
            duration_seconds=duration,
        )
    except Exception as exc:
        duration = time.perf_counter() - started_at
        tool_missing = isinstance(exc, FileNotFoundError)
        return _error_result(
            status=(
                CompilationStatus.TOOL_NOT_FOUND
                if tool_missing
                else CompilationStatus.EXECUTION_ERROR
            ),
            sources=sources,
            top_module=top_module,
            output_file=target,
            command=command_tuple,
            category=(
                CompilationErrorCategory.TOOL_UNAVAILABLE
                if tool_missing
                else CompilationErrorCategory.EXECUTION
            ),
            message=f"Could not execute Icarus Verilog compiler: {exc}",
            duration_seconds=duration,
        )

    duration = time.perf_counter() - started_at
    status = (
        CompilationStatus.SUCCEEDED
        if completed.returncode == 0
        else CompilationStatus.FAILED
    )
    return CompilationResult(
        status=status,
        source_files=sources,
        top_module=top_module,
        output_file=target,
        command=command_tuple,
        returncode=completed.returncode,
        stdout=completed.stdout,
        stderr=completed.stderr,
        duration_seconds=duration,
        error_category=(
            None if status is CompilationStatus.SUCCEEDED else CompilationErrorCategory.COMPILER
        ),
        message=(
            None
            if status is CompilationStatus.SUCCEEDED
            else f"Icarus Verilog exited with return code {completed.returncode}."
        ),
    )
