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

Compilation, simulation, and diagnostic analysis are implemented. Verification workflows and AI integration have not yet been implemented.

## Architecture

The `src/verilog_debugger` package uses separate modules for the planned responsibilities:

| Path | Responsibility |
| --- | --- |
| `app.py` | Basic command-line entry point for the foundation. |
| `engines/` | Icarus compilation and simulation runtime support. |
| `diagnostics/` | Structured compiler and simulation evidence analysis. |
| `verification/` | Future organization and execution of verification cases. |
| `ai/` | Future AI integration; no agent is implemented in this stage. |
| `tests/` | Pytest tests for the Python project. |

## Requirements

- Python 3.13 (the project is developed with Python 3.13.7).
- Icarus Verilog 12.0 for the planned compile and simulation features.
- GTKWave 3.3.48 is useful for viewing generated VCD waveform files.
- Git for source control.

Icarus Verilog and GTKWave are external applications; installing this Python package does not install or configure them. The engines invoke `iverilog` and `vvp` and expect them to be available on `PATH` (or accept executable names/paths in their Python APIs). GTKWave is not needed to compile or run simulations; it can inspect VCD files later.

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

When `output_file` is omitted, the engine writes a `.vvp` file beside the first source file. Compilation only creates the simulation artifact; it does not determine whether a design passes verification.

Run compilation unit tests and real Icarus integration tests with:

```powershell
python -m pytest tests/test_compilation.py
```

The Icarus integration tests are skipped when `iverilog` is unavailable. Run the complete project test suite with `python -m pytest`.

## Simulation engine

Run a compiled `.vvp` artifact with `verilog_debugger.engines.run_simulation`. The result records the command, stdout, stderr, return code, elapsed time, and a structured status. The runtime must be available as `vvp` on `PATH`.

```python
from pathlib import Path

from verilog_debugger.engines import run_simulation

result = run_simulation(
    Path("counter_tb.vvp"),
    timeout_seconds=60,
)

print("Command:", result.command)
print("Status:", result.status.value)
print("Return code:", result.returncode)
print("Simulation output:", result.stdout)
print("Simulation errors:", result.stderr)
```

To request a VCD check, the compiled testbench must include `$dumpfile` and `$dumpvars`. The engine runs the artifact and verifies that the expected file was created or changed during that run. A waveform path can be supplied explicitly; otherwise, `generate_waveform=True` expects a `.vcd` file with the same base name as the `.vvp` artifact in the working directory.

```verilog
initial begin
    $dumpfile("counter_tb.vcd");
    $dumpvars(0, counter_tb);
end
```

```python
result = run_simulation(
    Path("counter_tb.vvp"),
    generate_waveform=True,
    waveform_file=Path("counter_tb.vcd"),
)

if result.waveform_generated:
    print("Waveform:", result.generated_waveform_path)
else:
    print("Waveform issue:", result.message)
```

Set `working_directory` when the testbench writes relative data or waveform paths somewhere other than the current directory. Waveform generation is performed by the testbench system tasks; the engine does not rewrite compiled artifacts or require GTKWave.

Run simulation unit and Icarus integration tests with:

```powershell
python -m pytest tests/test_simulation.py
```

The real integration tests skip when either executable is missing or when the `vvp -V` startup probe fails. Unit tests still cover simulation process errors in that case.

## Diagnostic engine

The diagnostics package analyses the structured results from the compilation and simulation engines without changing their captured output. It returns immutable reports containing an overall status and one or more diagnostics. Each diagnostic includes severity, category, a summary, the original evidence, optional source location, and suggested next steps when the issue is recognizable.

Compiler output is classified when patterns are known, including syntax errors, likely undefined identifiers, port connection errors, missing modules, invalid expressions, declaration conflicts, and warnings. Unrecognized compiler lines are retained and reported without being discarded. Source paths and line numbers are extracted when present.

Simulation analysis distinguishes timeout, runtime/input failures, waveform failures, testbench failure markers, and assertion/fatal messages. A nonzero return code without a recognizable testbench failure is reported as a runtime failure; it is not automatically labelled an assertion.

Output expectations are optional. Use expected markers for substring checks, or expected lines for exact ordered stdout comparison. Exact-line checks report missing and unexpected lines. If no expectations are supplied, stdout is preserved as evidence and is not judged.

```python
from verilog_debugger.diagnostics import (
    analyze_compilation_result,
    analyze_simulation_result,
    combine_diagnostic_reports,
)
from verilog_debugger.engines import compile_verilog, run_simulation

compilation = compile_verilog(["rtl/counter.v", "rtl/counter_tb.v"], top_module="counter_tb")
compiler_report = analyze_compilation_result(compilation)

simulation_report = None
if compilation.succeeded:
    simulation = run_simulation(compilation.output_file)
    simulation_report = analyze_simulation_result(
        simulation,
        expected_markers=("TEST_PASS",),
        expected_lines=("TEST_PASS",),
    )

report = (
    combine_diagnostic_reports(compiler_report, simulation_report)
    if simulation_report is not None
    else compiler_report
)
print("Diagnostic status:", report.status.value)
for diagnostic in report.diagnostics:
    print(diagnostic.severity.value, diagnostic.category.value, diagnostic.summary)
    print("Evidence:", diagnostic.evidence)
```

Run the complete suite, including compiler and simulation diagnostic tests, with:

```powershell
python -m pytest
```

## Development status

This repository includes Python APIs for compilation, simulation, and diagnostic analysis. The diagnostic engine consumes the existing structured engine results and does not execute tools or modify source designs. Automated test generation and re-verification workflows and AI integration remain future work.
