# AI-Powered Verilog Debugging and Verification Assistant

A Python application for debugging and verifying Verilog HDL designs with Icarus Verilog. It combines compiler and simulator evidence with optional AI explanations and suggested corrections.

## Objectives

The assistant will help users compile Verilog source and testbench files, run simulations, and understand the resulting evidence. Compiler diagnostics and testbench outcomes remain the authority for pass or fail. An AI assistant may explain diagnostic evidence and suggest changes, but it will not independently declare a design correct.

## Planned features

- Compile user-provided Verilog with Icarus Verilog and retain compiler output. The engine accepts one or more source files and an optional top-level module.
- Run compiled simulations and collect their output and exit status.
- Organize compilation and simulation diagnostics for review.
- Generate additional testbench proposals and re-run selected cases against proposed design changes.
- Provide optional AI-assisted explanations and suggested corrections grounded in tool output.
- Provide a local Streamlit interface for submitting designs and reviewing results.

Compilation, simulation, diagnostic analysis, verification workflows, and optional AI-assisted explanations are implemented. The Streamlit interface supports upload handling, explicit compilation, and testbench simulation/verification. AI controls and re-verification remain later UI work.

## Architecture

The `src/verilog_debugger` package uses separate modules for the planned responsibilities:

| Path | Responsibility |
| --- | --- |
| `app.py` | Basic command-line entry point for the foundation. |
| `engines/` | Icarus compilation and simulation runtime support. |
| `diagnostics/` | Structured compiler and simulation evidence analysis. |
| `verification/` | Validated cases, isolated execution, evidence reports, and baseline/candidate comparison. |
| `ai/` | Evidence-grounded diagnostic assistant, testbench proposal generation, validated response models, and isolated Gemini API adapter. |
| `ui/` | Local Streamlit layout, safe upload conversion, and reusable result renderers. |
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

The project runtime dependencies are Google's official `google-genai` Python SDK and Streamlit. `requirements.txt` also includes pytest for development and testing.

If PowerShell blocks activation due to the current execution policy, activate the environment in the current PowerShell process with:

```powershell
Set-ExecutionPolicy -Scope Process -ExecutionPolicy Bypass
.\.venv\Scripts\Activate.ps1
```

Run the application entry point and tests:

```powershell
python -m verilog_debugger
python -m pytest
```

The editable install makes the `src` package importable in the virtual environment and installs the `verilog-debugger` command. The `src` layout is also configured for pytest.

Run the local UI from the repository root with:

```powershell
python -m streamlit run src/verilog_debugger/ui/streamlit_app.py --server.address 127.0.0.1
```

## Streamlit user interface

The local LogicLens Streamlit interface is launched from the repository root with:

```powershell
python -m streamlit run src/verilog_debugger/ui/streamlit_app.py --server.address 127.0.0.1
```

LogicLens uses a compact project sidebar, a centered upload workspace, and separate Run Results, Diagnostics, Verification, and AI Assistant views. Upload one or more design HDL files separately from testbench/helper HDL files in Workspace. The design top-level module is an optional compile-only setting; the testbench top-level module is an independent simulation setting and has no assumed universal module name. For example, enter `tb_prng` for a testbench declared as `module tb_prng`.

The supplied LogicLens logo is stored under `src/verilog_debugger/ui/assets/` and included as package data. The sidebar uses a lossless crop of transparent margins so the original logo keeps its proportions at a compact size. The supplied LogicLens favicon is also stored in the UI assets directory and is used for the browser tab; its transparent margins are trimmed without changing the mark's proportions.

Compilation and simulation only run after their corresponding buttons are pressed. The UI calls the existing compiler and verification runner, shows stage progress, and separates compilation status, simulation status, and verification outcome. Simulation completion without supplied expected outputs is reported as not assessed, rather than as a verification pass. Gemini explanations are not wired into this stage.

VCD files produced during simulation are collected and validated before the temporary run workspace is removed. Valid waveforms remain attached to the result and can be downloaded from Run results. Missing or invalid waveform files are reported separately and do not change verification status.

Uploads must be UTF-8 text with `.v`, `.sv`, `.vh`, or `.svh` extensions. The UI validates names as flat filenames and rejects empty files, duplicates, invalid encoding, and path components before passing contents to the backend.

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

## AI debugging assistant

The optional AI layer consumes the existing `DiagnosticReport` objects and only the Verilog source contents explicitly passed by the caller. It does not search the repository, open source paths, run Icarus, or modify files. A provider-neutral `StructuredAIClient` boundary keeps the assistant logic separate from the Gemini SDK adapter, which requests JSON using a response schema.

AI results include an explanation, likely causes, proposed corrections with rationale, confidence and uncertainty, and references to supplied evidence. Each reference is checked against the original diagnostic text or source content before the result is returned. Corrections remain suggestions. The AI response schema fixes `verification_status` to `not_assessed_by_ai`; compilation and simulation outcomes remain owned by Icarus, VVP, and explicit testbench expectations.

The official `google-genai` Python SDK is installed with the project dependencies. The default model is `gemini-3.5-flash-lite`, which Google lists as a stable model with standard inference available on the Free Tier. Free-tier access and quotas depend on Google AI Studio project eligibility and current limits; the integration does not require a paid-tier configuration. To configure the integration in PowerShell, set these variables in the terminal where the app will run. Keep the actual key private:

```powershell
$env:GEMINI_API_KEY = 'your-gemini-api-key-here'
$env:GEMINI_MODEL = 'gemini-3.5-flash-lite'
$env:VERILOG_DEBUGGER_AI_TIMEOUT_SECONDS = '30'
```

`.env.example` documents these settings and contains only placeholders. `.env` is ignored by Git. The application reads process environment variables directly and does not automatically load `.env` files.

Example Python usage (assuming `compiler_report` and `simulation_report` were produced by the existing diagnostic APIs):

```python
from pathlib import Path

from verilog_debugger.ai import DebuggingAssistant, GeminiClient

client = GeminiClient.from_environment()
assistant = DebuggingAssistant(client)
analysis = assistant.analyze(
    source_files={
        Path("rtl/counter.v"): Path("rtl/counter.v").read_text(encoding="utf-8"),
        Path("tb/counter_tb.v"): Path("tb/counter_tb.v").read_text(encoding="utf-8"),
    },
    compilation_report=compiler_report,
    simulation_report=simulation_report,
)

print(analysis.summary)
print("Verification status:", analysis.verification_status)
for issue in analysis.issues:
    print(issue.title, issue.explanation)
    for suggestion in issue.suggested_corrections:
        print("Suggestion:", suggestion.suggested_change)
        print("Why:", suggestion.rationale)
```

The caller should pass only files relevant to the reported issue. Source contents and diagnostics are sent to the configured Gemini model for analysis. Google currently indicates that Gemini Free Tier data may be used to improve its products, so do not send confidential designs unless that handling is acceptable for your project. Free-tier availability is subject to Google project eligibility and quotas. Do not place API keys in source code, tests, issue descriptions, or committed files.

Run AI unit tests with the complete suite or directly with:

```powershell
python -m pytest tests/test_ai_assistant.py
```

The mocked AI tests do not require an API key or a network connection. They cover structured response validation and provider authentication, quota, timeout, network, and malformed-response errors. A live integration test is skipped unless both `RUN_GEMINI_INTEGRATION_TESTS=1` and `GEMINI_API_KEY` are set. It uses `GEMINI_MODEL` when configured, or the documented default.

To run the live test in PowerShell without echoing the API key, enter it as a secure prompt. The key is placed in the current process environment only for this test and then removed:

```powershell
$geminiKey = Read-Host -AsSecureString 'Gemini API key'
$env:GEMINI_API_KEY = [System.Net.NetworkCredential]::new('', $geminiKey).Password
$env:RUN_GEMINI_INTEGRATION_TESTS = '1'
python -m pytest tests/test_ai_assistant.py -k live_gemini
Remove-Item Env:GEMINI_API_KEY
Remove-Item Env:RUN_GEMINI_INTEGRATION_TESTS
Remove-Variable geminiKey
```

If `GEMINI_API_KEY` is already set in the current PowerShell session, run only:

```powershell
$env:RUN_GEMINI_INTEGRATION_TESTS = '1'
python -m pytest tests/test_ai_assistant.py -k live_gemini
Remove-Item Env:RUN_GEMINI_INTEGRATION_TESTS
```

This live test makes one Gemini API request and may consume the project's available free-tier quota.

## Automated test generation and re-verification

The `verilog_debugger.verification` package accepts source text and structured test cases, writes each case to a new temporary workspace, compiles with the existing Icarus engine, and invokes `vvp` only after compilation succeeds. It preserves the engine results and diagnostic reports, including stdout, stderr, return codes, and timeout information. Temporary workspaces are removed after each case. Filenames are restricted to plain Verilog source filenames, and the caller's original files are never opened for writing.

Each case records whether it is user-authored or AI-proposed. Expected lines and markers record whether they were provided by the user, proposed by AI, or explicitly approved by the user. AI-proposed expectations are not passed to diagnostic comparison, so successful execution with only AI-proposed expectations is reported as `completed_without_expectations`. Even a simulation that exits successfully is not considered a verified pass unless approved expectations are satisfied.

```python
from pathlib import Path

from verilog_debugger.verification import (
    ExpectationOrigin,
    ExpectedOutcome,
    SourceFile,
    VerificationCase,
    approve_expectations,
    run_verification,
)

design = (
    SourceFile("counter.v", Path("rtl/counter.v").read_text(encoding="utf-8")),
)
case = VerificationCase(
    case_id="counter-reset",
    name="Counter resets to zero",
    testbench_sources=(
        SourceFile("counter_tb.v", Path("tests/counter_tb.v").read_text(encoding="utf-8")),
    ),
    top_module="counter_tb",
    expected=ExpectedOutcome(
        origin=ExpectationOrigin.USER_PROVIDED,
        lines=("RESET_PASS",),
    ),
)
run = run_verification(design, (case,))
for result in run.case_results:
    print(result.case.name, result.outcome.value)
    if result.compilation:
        print("Compile:", result.compilation.returncode, result.compilation.stderr)
    if result.simulation:
        print("Simulation:", result.simulation.returncode, result.simulation.stdout)
```

The optional generation API uses the same provider-neutral `StructuredAIClient` and can be supplied a `GeminiClient`. It returns a validated but unexecuted proposal with intended behavior, assumptions, proposed outputs, and uncertainty. The proposal must still be reviewed and run through the verification runner:

```python
from verilog_debugger.ai import GeminiClient, TestGenerationAssistant

generator = TestGenerationAssistant(GeminiClient.from_environment())
proposal = generator.generate(design_sources=design, design_context="Synchronous active-high reset.")
print(proposal.intended_behavior, proposal.assumptions, proposal.uncertainty)
print(
    "AI expected outputs are approved:",
    proposal.case.expected is not None and proposal.case.expected.approved,
)
# After human review, opt in explicitly before using these expectations:
reviewed_case = approve_expectations(proposal.case)
proposal_run = run_verification(design, (reviewed_case,))
```

Re-verification runs the same cases independently against original and proposed source snapshots. It does not modify either caller-owned source. Comparisons only call an outcome an improvement or regression when approved expectations provide a basis; cases without approved expectations and invalid cases are marked not evaluable.

```python
from verilog_debugger.verification import reverify_designs

comparison = reverify_designs(
    original_sources=design,
    proposed_sources=(SourceFile("counter.v", corrected_counter_text),),
    cases=(case,),
)
for item in comparison.comparisons:
    print(item.case_id, item.kind.value, item.reason)
```

Run the verification unit and Icarus integration tests with:

```powershell
python -m pytest tests/test_verification.py
```

The real-tool integration test is skipped when either `iverilog` or `vvp` is unavailable. AI generation tests use a mocked provider client and make no Gemini API requests.

## Development status

This repository includes Python APIs for compilation, simulation, diagnostic analysis, automated verification and re-verification, and optional AI-assisted explanations and testbench proposals. The Streamlit UI supports upload handling, compilation, and testbench simulation/verification. AI explanations and re-verification are not yet connected to the interface.
