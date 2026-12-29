"""Validate Streamlit uploads and convert them to backend source models."""

from __future__ import annotations

from collections.abc import Callable, Iterable
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Protocol

from verilog_debugger.ai import (
    AIClientError,
    AIAnalysis,
    DebuggingAssistant,
    GeneratedTestProposal,
    GeminiClient,
    StructuredAIClient,
    TestGenerationAssistant,
)
from verilog_debugger.diagnostics import analyze_compilation_result, analyze_simulation_result
from verilog_debugger.engines import CompilationResult, compile_verilog
from verilog_debugger.verification.models import (
    CaseOrigin,
    CaseResult,
    ExpectationOrigin,
    ExpectedOutcome,
    ReverificationReport,
    SourceFile,
    VerificationCase,
    VerificationRun,
    WaveformArtifact,
)
from verilog_debugger.verification.reverification import reverify_designs
from verilog_debugger.verification.runner import run_case, run_verification
from verilog_debugger.verification.validation import approve_expectations, validate_sources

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


class AIControllerError(RuntimeError):
    """Safe categorized error returned by UI AI orchestration functions."""

    def __init__(self, category: str, message: str) -> None:
        super().__init__(message)
        self.category = category


_AI_ERROR_MESSAGES = {
    "missing_credentials": "Gemini is not configured. Set GEMINI_API_KEY in the application environment.",
    "malformed_response": "Gemini returned a response that could not be safely validated.",
    "provider_failure": "The Gemini request could not be completed. Check API access and try again.",
    "invalid_input": "The supplied design or AI test proposal is invalid.",
    "configuration": "Gemini configuration is invalid. Check the model and timeout settings.",
    "diagnostic_failure": "The supplied diagnostic evidence could not be prepared safely.",
    "verification_failure": "The verification workflow could not complete. Review tool availability and try again.",
}


def _safe_ai_error(exc: AIClientError) -> AIControllerError:
    """Map provider errors to safe UI categories without forwarding SDK text."""
    if exc.category == "configuration":
        category = "missing_credentials" if "GEMINI_API_KEY" in str(exc) else "configuration"
    elif exc.category == "invalid_response":
        category = "malformed_response"
    else:
        category = "provider_failure"
    return AIControllerError(category, _AI_ERROR_MESSAGES[category])


def _resolve_ai_client(client: StructuredAIClient | None) -> StructuredAIClient:
    """Use an injected client in tests or construct Gemini from environment."""
    if client is not None:
        return client
    try:
        return GeminiClient.from_environment()
    except AIClientError as exc:
        raise _safe_ai_error(exc) from None
    except Exception as exc:
        raise AIControllerError(
            "configuration", _AI_ERROR_MESSAGES["configuration"]
        ) from None


def _raise_safe_ai_error(exc: Exception) -> None:
    if isinstance(exc, AIClientError):
        raise _safe_ai_error(exc) from None
    if isinstance(exc, ValueError):
        category = "invalid_input"
    else:
        category = "provider_failure"
    raise AIControllerError(category, _AI_ERROR_MESSAGES[category]) from None


def explain_diagnostics(
    source_files: tuple[SourceFile, ...] = (),
    *,
    compilation_result: CompilationResult | None = None,
    case_result: CaseResult | None = None,
    client: StructuredAIClient | None = None,
) -> AIAnalysis:
    """Ask Gemini to explain supplied compiler/simulator evidence and source text."""
    try:
        compilation = compilation_result or (case_result.compilation if case_result else None)
        simulation = case_result.simulation if case_result is not None else None
    except Exception:
        raise AIControllerError("invalid_input", _AI_ERROR_MESSAGES["invalid_input"]) from None
    try:
        supplied_sources = tuple(source_files)
    except TypeError:
        raise AIControllerError(
            "invalid_input", _AI_ERROR_MESSAGES["invalid_input"]
        ) from None
    if any(
        not isinstance(source, SourceFile)
        or not isinstance(source.filename, str)
        or not source.filename.strip()
        or not isinstance(source.content, str)
        or not source.content.strip()
        for source in supplied_sources
    ):
        raise AIControllerError(
            "invalid_input", _AI_ERROR_MESSAGES["invalid_input"]
        )
    source_names = tuple(source.filename.casefold() for source in supplied_sources)
    if len(set(source_names)) != len(source_names):
        raise AIControllerError(
            "invalid_input", _AI_ERROR_MESSAGES["invalid_input"]
        )
    valid_sources = supplied_sources
    if compilation is None and simulation is None and not valid_sources:
        raise AIControllerError(
            "invalid_input",
            "Provide source files or compiler/simulation evidence before requesting an explanation.",
        )
    try:
        compilation_report = (
            analyze_compilation_result(compilation) if compilation is not None else None
        )
        simulation_report = None
        if case_result is not None and simulation is not None:
            expected = case_result.case.expected
            approved = expected if expected is not None and expected.approved else None
            simulation_report = analyze_simulation_result(
                simulation,
                expected_lines=approved.lines if approved is not None and approved.lines else None,
                expected_markers=approved.markers if approved is not None and approved.markers else None,
            )
    except (TypeError, ValueError, AttributeError):
        raise AIControllerError("invalid_input", _AI_ERROR_MESSAGES["invalid_input"]) from None
    except Exception:
        raise AIControllerError(
            "diagnostic_failure", _AI_ERROR_MESSAGES["diagnostic_failure"]
        ) from None
    source_text = {source.filename: source.content for source in valid_sources}
    try:
        assistant = DebuggingAssistant(_resolve_ai_client(client))
        return assistant.analyze(
            source_files=source_text,
            compilation_report=compilation_report,
            simulation_report=simulation_report,
        )
    except AIControllerError:
        raise
    except Exception as exc:
        _raise_safe_ai_error(exc)


def generate_testbench_proposal(
    design_sources: tuple[SourceFile, ...],
    *,
    design_context: str = "",
    client: StructuredAIClient | None = None,
) -> GeneratedTestProposal:
    """Generate one validated, unexecuted testbench proposal."""
    try:
        assistant = TestGenerationAssistant(_resolve_ai_client(client))
        return assistant.generate(
            design_sources=design_sources,
            design_context=design_context,
        )
    except AIControllerError:
        raise
    except Exception as exc:
        _raise_safe_ai_error(exc)


def _selected_cases(
    selected: Iterable[VerificationCase | GeneratedTestProposal],
    approved_expectation_case_ids: Iterable[str],
) -> tuple[VerificationCase, ...]:
    """Resolve selected proposal models and apply only explicitly requested approvals."""
    approval_ids = tuple(approved_expectation_case_ids)
    if any(not isinstance(case_id, str) for case_id in approval_ids):
        raise AIControllerError("invalid_input", _AI_ERROR_MESSAGES["invalid_input"])
    if len(set(approval_ids)) != len(approval_ids):
        raise AIControllerError("invalid_input", _AI_ERROR_MESSAGES["invalid_input"])
    cases = tuple(
        value.case if isinstance(value, GeneratedTestProposal) else value
        for value in selected
    )
    if any(
        not isinstance(case, VerificationCase)
        or not isinstance(case.case_id, str)
        or not case.case_id.strip()
        for case in cases
    ):
        raise AIControllerError("invalid_input", _AI_ERROR_MESSAGES["invalid_input"])
    selected_case_ids = tuple(case.case_id for case in cases)
    if len(set(selected_case_ids)) != len(selected_case_ids):
        raise AIControllerError("invalid_input", _AI_ERROR_MESSAGES["invalid_input"])
    selected_ids = set(selected_case_ids)
    if not set(approval_ids).issubset(selected_ids):
        raise AIControllerError("invalid_input", _AI_ERROR_MESSAGES["invalid_input"])

    prepared: list[VerificationCase] = []
    for case in cases:
        if not isinstance(case, VerificationCase):
            raise AIControllerError("invalid_input", _AI_ERROR_MESSAGES["invalid_input"])
        if (
            case.case_id in approval_ids
            and case.expected is not None
            and case.expected.origin is ExpectationOrigin.AI_PROPOSED
        ):
            try:
                case = approve_expectations(case)
            except ValueError:
                raise AIControllerError(
                    "invalid_input", _AI_ERROR_MESSAGES["invalid_input"]
                ) from None
        elif case.case_id in approval_ids and (
            case.expected is None or case.expected.approved
        ):
            raise AIControllerError("invalid_input", _AI_ERROR_MESSAGES["invalid_input"])
        prepared.append(case)
    return tuple(prepared)


def execute_test_proposals(
    design_sources: tuple[SourceFile, ...],
    selected_proposals: Iterable[GeneratedTestProposal | VerificationCase],
    *,
    approved_expectation_case_ids: Iterable[str] = (),
) -> VerificationRun:
    """Run selected proposals; AI expectations require explicit case-ID approval."""
    try:
        cases = _selected_cases(
            selected_proposals, approved_expectation_case_ids
        )
    except AIControllerError:
        raise
    except Exception:
        raise AIControllerError(
            "invalid_input", _AI_ERROR_MESSAGES["invalid_input"]
        ) from None
    try:
        return run_verification(design_sources, cases)
    except Exception:
        raise AIControllerError(
            "verification_failure", _AI_ERROR_MESSAGES["verification_failure"]
        ) from None


def reverify_candidate_design(
    original_sources: tuple[SourceFile, ...],
    candidate_sources: tuple[SourceFile, ...],
    selected_cases: Iterable[GeneratedTestProposal | VerificationCase],
    *,
    approved_expectation_case_ids: Iterable[str] = (),
) -> ReverificationReport:
    """Re-run identical selected cases against original and candidate source text."""
    try:
        cases = _selected_cases(selected_cases, approved_expectation_case_ids)
    except AIControllerError:
        raise
    except Exception:
        raise AIControllerError(
            "invalid_input", _AI_ERROR_MESSAGES["invalid_input"]
        ) from None
    try:
        return reverify_designs(
            original_sources=original_sources,
            proposed_sources=candidate_sources,
            cases=cases,
        )
    except Exception:
        raise AIControllerError(
            "verification_failure", _AI_ERROR_MESSAGES["verification_failure"]
        ) from None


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
