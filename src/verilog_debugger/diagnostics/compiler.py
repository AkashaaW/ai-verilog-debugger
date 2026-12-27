"""Analysis of structured Icarus Verilog compiler results."""

from __future__ import annotations

import re
from pathlib import Path

from verilog_debugger.diagnostics.models import (
    Diagnostic,
    DiagnosticCategory,
    DiagnosticReport,
    DiagnosticSeverity,
    make_report,
)
from verilog_debugger.engines.compilation import CompilationResult, CompilationStatus


_LOCATION = re.compile(
    r"^(?P<file>.+?):(?P<line>\d+)(?::(?P<column>\d+))?:\s*(?P<body>.*)$"
)
_WARNING = re.compile(r"\bwarning\s*:", re.IGNORECASE)
_ERROR = re.compile(r"\berror\s*:", re.IGNORECASE)


def _classify_compiler_line(
    line: str,
    compilation_failed: bool,
) -> tuple[DiagnosticCategory, DiagnosticSeverity, str, tuple[str, ...]]:
    """Classify one compiler message without requiring a specific wording."""
    lowered = line.lower()
    if _WARNING.search(line):
        if "implicit definition of wire" in lowered or "implicit wire" in lowered:
            return (
                DiagnosticCategory.IMPLICIT_NET_WARNING,
                DiagnosticSeverity.WARNING,
                "An undeclared identifier is being treated as an implicit net.",
                ("Declare the intended signal explicitly and check its spelling.",),
            )
        if "port " in lowered and "expect" in lowered and "got" in lowered:
            return (
                DiagnosticCategory.PORT_WIDTH_WARNING,
                DiagnosticSeverity.WARNING,
                "A connected signal width differs from the declared port width.",
                ("Check the port and connected signal widths and extend or truncate intentionally.",),
            )
        if any(phrase in lowered for phrase in ("not driven", "unused", "no driver")):
            return (
                DiagnosticCategory.SIGNAL_USAGE_WARNING,
                DiagnosticSeverity.WARNING,
                "Icarus Verilog reported a signal usage or driver warning.",
                ("Check whether the signal is intentionally unused or needs a driver.",),
            )
        return (
            DiagnosticCategory.COMPILER_WARNING,
            DiagnosticSeverity.WARNING,
            "Icarus Verilog reported a warning.",
            ("Review the warning and confirm whether it affects the intended design.",),
        )

    if "syntax error" in lowered or "malformed statement" in lowered:
        return (
            DiagnosticCategory.COMPILER_SYNTAX,
            DiagnosticSeverity.ERROR,
            "The Verilog source contains a syntax error.",
            ("Check the reported source location and nearby delimiters, keywords, and statements.",),
        )
    if any(
        phrase in lowered
        for phrase in (
            "unable to bind",
            "not declared",
            "undeclared",
            "implicit definition of wire",
            "could not find variable",
        )
    ):
        return (
            DiagnosticCategory.UNDEFINED_IDENTIFIER,
            DiagnosticSeverity.ERROR,
            "A referenced identifier may be undeclared or out of scope.",
            ("Check the identifier spelling, declaration, and scope.",),
        )
    if any(
        phrase in lowered
        for phrase in (
            "unknown module type",
            "module not found",
            "could not find module",
            "unknown module",
        )
    ):
        return (
            DiagnosticCategory.MODULE_NOT_FOUND,
            DiagnosticSeverity.ERROR,
            "A referenced module definition could not be found.",
            ("Check the module name and include the file that defines it.",),
        )
    if any(
        phrase in lowered
        for phrase in (
            "not a port of",
            "wrong number of ports",
            "port connection",
            "port ",
        )
    ):
        return (
            DiagnosticCategory.PORT_CONNECTION,
            DiagnosticSeverity.ERROR,
            "A module port connection may not match its declaration.",
            ("Compare instance connections with the module port names and ordering.",),
        )
    if any(
        phrase in lowered
        for phrase in ("invalid expression", "unable to elaborate", "expression width")
    ):
        return (
            DiagnosticCategory.INVALID_EXPRESSION,
            DiagnosticSeverity.ERROR,
            "An expression could not be interpreted or elaborated as written.",
            ("Check operand types, widths, and the expression at the reported location.",),
        )
    if any(
        phrase in lowered
        for phrase in (" redeclared", "already declared", "duplicate declaration")
    ):
        return (
            DiagnosticCategory.DECLARATION,
            DiagnosticSeverity.ERROR,
            "A declaration may be duplicated or conflict with another declaration.",
            ("Check declarations with the same name in the reported scope.",),
        )

    if _ERROR.search(line):
        return (
            DiagnosticCategory.COMPILER_ERROR,
            DiagnosticSeverity.ERROR,
            "Icarus Verilog reported a compiler error.",
            (),
        )
    if compilation_failed:
        return (
            DiagnosticCategory.UNKNOWN_COMPILER_MESSAGE,
            DiagnosticSeverity.ERROR,
            "Compilation failed, but this compiler message did not match a known pattern.",
            (),
        )
    return (
        DiagnosticCategory.UNKNOWN_COMPILER_MESSAGE,
        DiagnosticSeverity.INFORMATION,
        "Compiler output was preserved but did not match a known diagnostic pattern.",
        (),
    )


def analyze_compilation_result(result: CompilationResult) -> DiagnosticReport:
    """Classify compiler messages while retaining their original evidence."""
    if result.status not in (CompilationStatus.SUCCEEDED, CompilationStatus.FAILED):
        message = result.message or f"Compilation ended with status {result.status.value}."
        return make_report(
            (
                Diagnostic(
                    category=DiagnosticCategory.COMPILER_EXECUTION,
                    severity=DiagnosticSeverity.ERROR,
                    summary=f"Compilation could not complete: {result.status.value}.",
                    message=message,
                    evidence="\n".join(part for part in (result.stdout, result.stderr) if part),
                    suggested_next_steps=(
                        "Resolve the compilation input or process problem and try again.",
                    ),
                ),
            )
        )

    diagnostics: list[Diagnostic] = []
    compilation_failed = result.status is CompilationStatus.FAILED
    for stream in (result.stderr, result.stdout):
        for raw_line in stream.splitlines():
            if not raw_line.strip():
                continue
            location = _LOCATION.match(raw_line.strip())
            source_file = None
            line_number = None
            message = raw_line.strip()
            if location is not None:
                source_file = Path(location.group("file"))
                line_number = int(location.group("line"))
                message = location.group("body").strip() or raw_line.strip()

            category, severity, summary, next_steps = _classify_compiler_line(
                message,
                compilation_failed,
            )
            diagnostics.append(
                Diagnostic(
                    category=category,
                    severity=severity,
                    summary=summary,
                    message=message,
                    evidence=raw_line,
                    source_file=source_file,
                    line_number=line_number,
                    suggested_next_steps=next_steps,
                )
            )

    if compilation_failed and not any(
        diagnostic.severity is DiagnosticSeverity.ERROR for diagnostic in diagnostics
    ):
        diagnostics.append(
            Diagnostic(
                category=DiagnosticCategory.COMPILER_ERROR,
                severity=DiagnosticSeverity.ERROR,
                summary="Compilation failed without compiler text output.",
                message=result.message or "Icarus Verilog returned a failure status.",
                evidence="",
            )
        )
    elif not diagnostics:
        diagnostics.append(
            Diagnostic(
                category=DiagnosticCategory.COMPILATION_SUCCESS,
                severity=DiagnosticSeverity.INFORMATION,
                summary="Compilation completed successfully.",
                message="Icarus Verilog returned success and emitted no diagnostics.",
            )
        )

    return make_report(tuple(diagnostics))
