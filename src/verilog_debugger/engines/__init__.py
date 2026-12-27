"""Compilation and simulation engines."""

from verilog_debugger.engines.compilation import (
    CompilationErrorCategory,
    CompilationResult,
    CompilationStatus,
    compile_verilog,
)
from verilog_debugger.engines.simulation import (
    SimulationErrorCategory,
    SimulationResult,
    SimulationStatus,
    run_simulation,
)

__all__ = [
    "CompilationErrorCategory",
    "CompilationResult",
    "CompilationStatus",
    "SimulationErrorCategory",
    "SimulationResult",
    "SimulationStatus",
    "compile_verilog",
    "run_simulation",
]
