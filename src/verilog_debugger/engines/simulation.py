"""Icarus Verilog simulation runtime support."""

from __future__ import annotations

import math
import shutil
import subprocess
import time
from dataclasses import dataclass
from enum import Enum
from pathlib import Path


class SimulationStatus(str, Enum):
    """Outcome of one simulation attempt."""

    SUCCEEDED = "succeeded"
    FAILED = "failed"
    INPUT_ERROR = "input_error"
    RUNTIME_NOT_FOUND = "runtime_not_found"
    TIMED_OUT = "timed_out"
    EXECUTION_ERROR = "execution_error"
    WAVEFORM_NOT_GENERATED = "waveform_not_generated"


class SimulationErrorCategory(str, Enum):
    """Category for a simulation or process failure."""

    INPUT = "input"
    RUNTIME = "runtime"
    TIMEOUT = "timeout"
    EXECUTION = "execution"
    WAVEFORM = "waveform"


@dataclass(frozen=True)
class SimulationResult:
    """Structured outcome and process evidence from a ``vvp`` run."""

    status: SimulationStatus
    simulation_file: Path
    command: tuple[str, ...]
    returncode: int | None = None
    stdout: str = ""
    stderr: str = ""
    duration_seconds: float | None = None
    waveform_requested: bool = False
    expected_waveform_path: Path | None = None
    generated_waveform_path: Path | None = None
    error_category: SimulationErrorCategory | None = None
    message: str | None = None

    @property
    def succeeded(self) -> bool:
        """Whether the simulation completed and any requested waveform exists."""
        return self.status is SimulationStatus.SUCCEEDED

    @property
    def success(self) -> bool:
        """Boolean success alias for callers that prefer a noun."""
        return self.succeeded

    @property
    def waveform_generated(self) -> bool:
        """Whether a requested VCD was observed being created or updated."""
        return self.generated_waveform_path is not None


def _as_text(value: str | bytes | None) -> str:
    """Normalize subprocess output, including bytes from timeout exceptions."""
    if value is None:
        return ""
    if isinstance(value, bytes):
        return value.decode("utf-8", errors="replace")
    return value


def _waveform_signature(path: Path) -> tuple[int, int] | None:
    """Return file size and modification time, or ``None`` if it is absent."""
    try:
        stat = path.stat()
    except OSError:
        return None
    return stat.st_size, stat.st_mtime_ns


def _new_waveform_path(
    path: Path | None,
    before: tuple[int, int] | None,
) -> Path | None:
    """Return the waveform path only if it appeared or changed this run."""
    if path is None:
        return None
    after = _waveform_signature(path)
    return path if after is not None and after != before else None


def _failure_result(
    *,
    status: SimulationStatus,
    simulation_file: Path,
    command: tuple[str, ...],
    category: SimulationErrorCategory,
    message: str,
    waveform_requested: bool,
    expected_waveform_path: Path | None,
    stdout: str = "",
    stderr: str = "",
    returncode: int | None = None,
    duration_seconds: float | None = None,
    generated_waveform_path: Path | None = None,
) -> SimulationResult:
    """Build a consistent result for a failure before or during execution."""
    return SimulationResult(
        status=status,
        simulation_file=simulation_file,
        command=command,
        returncode=returncode,
        stdout=stdout,
        stderr=stderr,
        duration_seconds=duration_seconds,
        waveform_requested=waveform_requested,
        expected_waveform_path=expected_waveform_path,
        generated_waveform_path=generated_waveform_path,
        error_category=category,
        message=message,
    )


def run_simulation(
    simulation_file: str | Path,
    *,
    timeout_seconds: float = 60.0,
    runtime: str = "vvp",
    waveform_file: str | Path | None = None,
    generate_waveform: bool = False,
    working_directory: str | Path | None = None,
) -> SimulationResult:
    """Run a compiled Icarus ``.vvp`` artifact with the ``vvp`` runtime.

    Waveform dumping is controlled by ``$dumpfile`` and ``$dumpvars`` in the
    compiled testbench. Set ``generate_waveform`` to check for a default VCD
    named after the simulation artifact, or provide ``waveform_file`` to
    specify the expected path. Providing a waveform path also requests the
    waveform check. Existing files are only reported as generated if their
    size or modification time changes during this run.
    """
    try:
        artifact = Path(simulation_file).expanduser().resolve()
        workdir = (
            Path(working_directory).expanduser().resolve()
            if working_directory is not None
            else Path.cwd()
        )
        provided_waveform = (
            Path(waveform_file).expanduser() if waveform_file is not None else None
        )
    except (TypeError, ValueError, OSError) as exc:
        return _failure_result(
            status=SimulationStatus.INPUT_ERROR,
            simulation_file=Path("."),
            command=(),
            category=SimulationErrorCategory.INPUT,
            message=f"Invalid simulation or waveform path: {exc}",
            waveform_requested=generate_waveform or waveform_file is not None,
            expected_waveform_path=None,
        )

    waveform_requested = generate_waveform or provided_waveform is not None
    expected_waveform = provided_waveform
    if waveform_requested:
        if expected_waveform is None:
            expected_waveform = Path(f"{artifact.stem}.vcd")
        if not expected_waveform.is_absolute():
            expected_waveform = workdir / expected_waveform
        expected_waveform = expected_waveform.resolve()

    if (
        not isinstance(timeout_seconds, (int, float))
        or not math.isfinite(timeout_seconds)
        or timeout_seconds <= 0
    ):
        return _failure_result(
            status=SimulationStatus.INPUT_ERROR,
            simulation_file=artifact,
            command=(),
            category=SimulationErrorCategory.INPUT,
            message="timeout_seconds must be a finite number greater than zero.",
            waveform_requested=waveform_requested,
            expected_waveform_path=expected_waveform,
        )

    if not artifact.is_file():
        return _failure_result(
            status=SimulationStatus.INPUT_ERROR,
            simulation_file=artifact,
            command=(),
            category=SimulationErrorCategory.INPUT,
            message=f"Compiled simulation artifact not found: {artifact}",
            waveform_requested=waveform_requested,
            expected_waveform_path=expected_waveform,
        )

    if not workdir.is_dir():
        return _failure_result(
            status=SimulationStatus.INPUT_ERROR,
            simulation_file=artifact,
            command=(),
            category=SimulationErrorCategory.INPUT,
            message=f"Working directory not found: {workdir}",
            waveform_requested=waveform_requested,
            expected_waveform_path=expected_waveform,
        )

    resolved_runtime = shutil.which(runtime)
    command = (resolved_runtime or runtime, str(artifact))
    if resolved_runtime is None:
        return _failure_result(
            status=SimulationStatus.RUNTIME_NOT_FOUND,
            simulation_file=artifact,
            command=command,
            category=SimulationErrorCategory.RUNTIME,
            message=(
                f"Icarus Verilog runtime {runtime!r} was not found. "
                "Install Icarus Verilog and ensure vvp is on PATH."
            ),
            waveform_requested=waveform_requested,
            expected_waveform_path=expected_waveform,
        )

    before_waveform = (
        _waveform_signature(expected_waveform)
        if expected_waveform is not None
        else None
    )
    started_at = time.perf_counter()
    try:
        completed = subprocess.run(
            list(command),
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            check=False,
            timeout=timeout_seconds,
            cwd=workdir,
        )
    except subprocess.TimeoutExpired as exc:
        duration = time.perf_counter() - started_at
        generated_waveform = _new_waveform_path(expected_waveform, before_waveform)
        return _failure_result(
            status=SimulationStatus.TIMED_OUT,
            simulation_file=artifact,
            command=command,
            category=SimulationErrorCategory.TIMEOUT,
            message=f"Simulation exceeded the {timeout_seconds:g}-second timeout.",
            waveform_requested=waveform_requested,
            expected_waveform_path=expected_waveform,
            stdout=_as_text(exc.stdout),
            stderr=_as_text(exc.stderr),
            duration_seconds=duration,
            generated_waveform_path=generated_waveform,
        )
    except Exception as exc:
        duration = time.perf_counter() - started_at
        tool_missing = isinstance(exc, FileNotFoundError)
        return _failure_result(
            status=(
                SimulationStatus.RUNTIME_NOT_FOUND
                if tool_missing
                else SimulationStatus.EXECUTION_ERROR
            ),
            simulation_file=artifact,
            command=command,
            category=(
                SimulationErrorCategory.RUNTIME
                if tool_missing
                else SimulationErrorCategory.EXECUTION
            ),
            message=f"Could not execute Icarus Verilog runtime: {exc}",
            waveform_requested=waveform_requested,
            expected_waveform_path=expected_waveform,
            duration_seconds=duration,
        )

    duration = time.perf_counter() - started_at
    generated_waveform = _new_waveform_path(expected_waveform, before_waveform)

    if completed.returncode != 0:
        return _failure_result(
            status=SimulationStatus.FAILED,
            simulation_file=artifact,
            command=command,
            category=SimulationErrorCategory.RUNTIME,
            message=f"vvp exited with return code {completed.returncode}.",
            waveform_requested=waveform_requested,
            expected_waveform_path=expected_waveform,
            stdout=completed.stdout,
            stderr=completed.stderr,
            returncode=completed.returncode,
            duration_seconds=duration,
            generated_waveform_path=generated_waveform,
        )

    if waveform_requested and generated_waveform is None:
        return _failure_result(
            status=SimulationStatus.WAVEFORM_NOT_GENERATED,
            simulation_file=artifact,
            command=command,
            category=SimulationErrorCategory.WAVEFORM,
            message=(
                "Simulation completed, but the expected waveform was not created "
                f"or updated: {expected_waveform}"
            ),
            waveform_requested=True,
            expected_waveform_path=expected_waveform,
            stdout=completed.stdout,
            stderr=completed.stderr,
            returncode=completed.returncode,
            duration_seconds=duration,
        )

    return SimulationResult(
        status=SimulationStatus.SUCCEEDED,
        simulation_file=artifact,
        command=command,
        returncode=completed.returncode,
        stdout=completed.stdout,
        stderr=completed.stderr,
        duration_seconds=duration,
        waveform_requested=waveform_requested,
        expected_waveform_path=expected_waveform,
        generated_waveform_path=generated_waveform,
    )
