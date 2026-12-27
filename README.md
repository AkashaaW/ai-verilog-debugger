# AI-Powered Verilog Debugging and Verification Assistant

A Python application for debugging and verifying Verilog HDL designs with Icarus Verilog. The project is being built in stages; the project foundation and compilation engine are in place.

## Objectives

The assistant will help users compile Verilog source and testbench files, run simulations, and understand the resulting evidence. Compiler diagnostics and testbench outcomes remain the authority for pass or fail. An AI assistant may explain diagnostic evidence and suggest changes, but it will not independently declare a design correct.

## Planned features

- Compile user-provided Verilog with Icarus Verilog and retain compiler output. The engine accepts one or more source files and an optional top-level module.
- Run compiled simulations and collect their output and exit status.
- Organize compilation and simulation diagnostics for review.
- Support additional verification cases and repeat verification after edits.
- Eventually provide AI-assisted explanations and suggested corrections grounded in tool output.
- Provide a user interface for submitting designs and reviewing results.

The compilation engine is implemented. Simulation execution, diagnostic analysis, verification workflows, and AI integration have not yet been implemented.

## Architecture

The `src/verilog_debugger` package uses separate modules for the planned responsibilities:

| Path | Responsibility |
| --- | --- |
| `app.py` | Basic command-line entry point for the foundation. |
| `engines/` | Icarus compilation support and future simulation engine. |
| `diagnostics/` | Future analysis of compiler and simulation evidence. |
| `verification/` | Future organization and execution of verification cases. |
| `ai/` | Future AI integration; no agent is implemented in this stage. |
| `tests/` | Pytest tests for the Python project. |

## Requirements

- Python 3.13 (the project is developed with Python 3.13.7).
- Icarus Verilog 12.0 for the planned compile and simulation features.
- GTKWave 3.3.48 is useful for viewing waveform files when waveform support is added.
- Git for source control.

Icarus Verilog and GTKWave are external applications; installing this Python package does not install or configure them. The compilation engine invokes `iverilog` and expects it to be available on `PATH` (or accepts a compiler executable path in its Python API). GTKWave is not used yet.

## Windows setup (PowerShell)

From the repository root, create and activate a virtual environment, then install the development dependency:

```powershell
py -3.13 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
python -m pip install -r requirements.txt
python -m pip install -e .
```

If PowerShell blocks activation due to the current execution policy, activate the environment in the current PowerShell process with:

```powershell
Set-ExecutionPolicy -Scope Process -ExecutionPolicy Bypass
.\.venv\Scripts\Activate.ps1
```

Run the foundation entry point and tests:

```powershell
python -m verilog_debugger
python -m pytest
```

The editable install makes the `src` package importable in the virtual environment and installs the `verilog-debugger` command. The `src` layout is also configured for pytest.

## Compilation engine

The Python API compiles one or more Verilog source files with Icarus Verilog. It supports a selected top-level module, an optional `.vvp` output path, and a configurable timeout. It captures the command, standard output, standard error, return code, and elapsed time in a `CompilationResult`. Input errors, compiler failures, missing Icarus, timeouts, and process execution errors have distinct statuses and error categories.

Icarus Verilog must be installed separately and `iverilog` must be available on `PATH`. In PowerShell, check the setup with:

```powershell
Get-Command iverilog
iverilog -V
```

If `Get-Command` cannot find `iverilog`, add the Icarus `bin` directory to the Windows `PATH` and open a new terminal. The application does not hardcode an installation location. The compiler API accepts a `compiler` argument if a specific executable name or path is needed.

Example Python usage:

```python
from pathlib import Path

from verilog_debugger.engines import CompilationStatus, compile_verilog

result = compile_verilog(
    [Path("rtl/counter.v"), Path("rtl/counter_tb.v")],
    top_module="counter_tb",
    output_file=Path("counter_tb.vvp"),
    timeout_seconds=30,
)

print("Command:", result.command)
print("Status:", result.status.value)
print("Return code:", result.returncode)
print("Compiler output:", result.stdout)
print("Compiler errors:", result.stderr)

if result.status is CompilationStatus.SUCCEEDED:
    print("Compiled artifact:", result.output_file)
else:
    print("Compilation issue:", result.error_category, result.message)
```

When `output_file` is omitted, the engine writes a `.vvp` file beside the first source file. Compilation only creates the simulation artifact; this engine does not run `vvp` or determine whether a design passes verification.

Run compilation unit tests and real Icarus integration tests with:

```powershell
python -m pytest tests/test_compilation.py
```

The Icarus integration tests are skipped when `iverilog` is unavailable. Run the complete project test suite with `python -m pytest`.

## Development status

This repository includes a Python API for compilation through `verilog_debugger.engines.compile_verilog`. It returns a `CompilationResult` with status, command, source paths, selected top module, output path, process output, return code, duration, and categorized errors. The command-line entry point remains a foundation status message; simulation execution and automated verification are not implemented yet.
