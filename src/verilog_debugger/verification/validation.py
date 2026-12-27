"""Input validation for designs and verification cases."""

from __future__ import annotations

import math
import re
from dataclasses import replace

from verilog_debugger.verification.models import (
    ExpectationOrigin,
    ExpectedOutcome,
    SourceFile,
    VerificationCase,
)

_FILENAME = re.compile(r"^[A-Za-z0-9_.-]+\.(?:v|sv|vh|svh)$", re.IGNORECASE)
_MODULE = re.compile(r"^[A-Za-z_][A-Za-z0-9_$]*$")
_WINDOWS_RESERVED_NAMES = {"CON", "PRN", "AUX", "NUL", *(f"COM{index}" for index in range(1, 10)), *(f"LPT{index}" for index in range(1, 10))}


def validate_sources(sources: tuple[SourceFile, ...], *, label: str) -> tuple[str, ...]:
    """Check named source text before writing it to an isolated workspace."""
    errors: list[str] = []
    if not sources:
        return (f"At least one {label} source file is required.",)
    seen: set[str] = set()
    for source in sources:
        if not isinstance(source, SourceFile):
            errors.append(f"Each {label} input must be a SourceFile value.")
            continue
        if not isinstance(source.filename, str) or not _FILENAME.fullmatch(source.filename):
            errors.append(f"Invalid {label} filename {source.filename!r}; use a plain .v/.sv/.vh/.svh filename.")
        else:
            stem = source.filename.rsplit(".", 1)[0].upper()
            if stem in _WINDOWS_RESERVED_NAMES or source.filename.startswith("."):
                errors.append(f"Invalid {label} filename {source.filename!r} for Windows.")
            folded = source.filename.casefold()
            if folded in seen:
                errors.append(f"Duplicate {label} filename: {source.filename}.")
            seen.add(folded)
        if not isinstance(source.content, str) or not source.content.strip():
            errors.append(f"{label.capitalize()} file {source.filename!r} must contain non-empty text.")
    return tuple(errors)


def validate_case(case: VerificationCase) -> tuple[str, ...]:
    """Return all structural/configuration errors for a verification case."""
    if not isinstance(case, VerificationCase):
        return ("case must be a VerificationCase value.",)
    errors: list[str] = []
    if not isinstance(case.case_id, str) or not case.case_id.strip():
        errors.append("case_id must be a non-empty string.")
    if not isinstance(case.name, str) or not case.name.strip():
        errors.append("name must be a non-empty string.")
    if not isinstance(case.top_module, str) or not _MODULE.fullmatch(case.top_module):
        errors.append("top_module must be a valid Verilog module identifier.")
    errors.extend(validate_sources(case.testbench_sources, label="testbench"))
    if not isinstance(case.timeout_seconds, (int, float)) or not math.isfinite(case.timeout_seconds) or case.timeout_seconds <= 0:
        errors.append("timeout_seconds must be finite and greater than zero.")
    expected = case.expected
    if expected is not None:
        if not isinstance(expected, ExpectedOutcome):
            errors.append("expected must be an ExpectedOutcome value or None.")
            return tuple(errors)
        if not expected.lines and not expected.markers:
            errors.append("An expected-output configuration must include at least one line or marker.")
        if any(not isinstance(value, str) or not value for value in (*expected.lines, *expected.markers)):
            errors.append("Expected output lines and markers must be non-empty strings.")
    return tuple(errors)


def approve_expectations(case: VerificationCase) -> VerificationCase:
    """Return an explicitly user-approved copy of an AI-proposed expectation."""
    if case.expected is None:
        raise ValueError("This case has no expected-output proposal to approve.")
    if case.expected.origin is not ExpectationOrigin.AI_PROPOSED:
        raise ValueError("Only AI-proposed expectations need explicit approval.")
    approved = ExpectedOutcome(
        ExpectationOrigin.USER_APPROVED,
        lines=case.expected.lines,
        markers=case.expected.markers,
    )
    return replace(case, expected=approved)

