"""Validated, provider-neutral models for AI diagnostic explanations."""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from enum import Enum
from typing import Any, Literal


class AIResponseValidationError(ValueError):
    """Raised when a model response is malformed or cites unsupported evidence."""


class Confidence(str, Enum):
    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"


_UNSUPPORTED_VERIFICATION_CLAIM = re.compile(
    r"(?:"
    r"\b(?:design|module|implementation|circuit)\s+(?:(?:is|was|has been|has)\s+)?"
    r"(?!not\b)(?:correct|verified|passed|passes|compiled|compiles|succeeded|successfully compiled)\b"
    r"|\b(?:all\s+|the\s+|these\s+|your\s+)?(?:tests?|simulations?|verification(?:\s+tests?)?|compilations?|checks?)"
    r"\s+(?:(?:have|has|were|was|are|is|did)\s+)?(?!not\b)"
    r"(?:passed|pass|passing|succeeded|succeeding|successful|completed successfully|green)\b"
    r"|\b(?:verified|passed|succeeded)\s+(?:the\s+)?"
    r"(?:design|module|implementation|circuit|tests?|simulation|verification)\b"
    r")",
    re.IGNORECASE,
)


def has_unsupported_verification_claim(text: str) -> bool:
    """Return whether text affirmatively claims successful design verification."""
    for match in _UNSUPPORTED_VERIFICATION_CLAIM.finditer(text):
        prefix = text[:match.start()]
        if re.search(r"\b(?:not|never)(?:\s+(?:yet|currently|fully|successfully))*\s+$", prefix, re.IGNORECASE):
            continue
        return True
    return False


@dataclass(frozen=True)
class EvidenceReference:
    """A citation to a supplied diagnostic or source excerpt."""

    reference_id: str
    quote: str


@dataclass(frozen=True)
class CorrectionSuggestion:
    """A proposed change; it is descriptive and never applied automatically."""

    target: str
    suggested_change: str
    rationale: str


@dataclass(frozen=True)
class IdentifiedIssue:
    """An evidence-grounded explanation of one potential design issue."""

    title: str
    explanation: str
    likely_causes: tuple[str, ...]
    evidence_references: tuple[EvidenceReference, ...]
    suggested_corrections: tuple[CorrectionSuggestion, ...]


@dataclass(frozen=True)
class AIAnalysis:
    """AI interpretation, explicitly separate from tool-verified outcomes."""

    summary: str
    issues: tuple[IdentifiedIssue, ...]
    confidence: Confidence
    uncertainty: str
    verification_status: Literal["not_assessed_by_ai"] = "not_assessed_by_ai"


def response_json_schema() -> dict[str, Any]:
    """Return the JSON Schema used by the Gemini structured-output adapter."""
    reference = {
        "type": "object",
        "properties": {"reference_id": {"type": "string"}, "quote": {"type": "string"}},
        "required": ["reference_id", "quote"],
        "additionalProperties": False,
    }
    correction = {
        "type": "object",
        "properties": {
            "target": {"type": "string"},
            "suggested_change": {"type": "string"},
            "rationale": {"type": "string"},
        },
        "required": ["target", "suggested_change", "rationale"],
        "additionalProperties": False,
    }
    issue = {
        "type": "object",
        "properties": {
            "title": {"type": "string"},
            "explanation": {"type": "string"},
            "likely_causes": {"type": "array", "items": {"type": "string"}},
            "evidence_references": {"type": "array", "items": reference},
            "suggested_corrections": {"type": "array", "items": correction},
        },
        "required": ["title", "explanation", "likely_causes", "evidence_references", "suggested_corrections"],
        "additionalProperties": False,
    }
    return {
        "type": "object",
        "properties": {
            "summary": {"type": "string"},
            "issues": {"type": "array", "items": issue},
            "confidence": {"type": "string", "enum": ["low", "medium", "high"]},
            "uncertainty": {"type": "string"},
            "verification_status": {"type": "string", "enum": ["not_assessed_by_ai"]},
        },
        "required": ["summary", "issues", "confidence", "uncertainty", "verification_status"],
        "additionalProperties": False,
    }


def _string_list(value: Any) -> bool:
    return isinstance(value, list) and all(isinstance(item, str) for item in value)


def parse_analysis(response_text: str, *, allowed_evidence: dict[str, str]) -> AIAnalysis:
    """Parse strict JSON and require each citation to quote supplied evidence."""
    try:
        raw = json.loads(response_text)
    except (TypeError, json.JSONDecodeError) as exc:
        raise AIResponseValidationError("The AI response was not valid JSON.") from exc
    expected = {"summary", "issues", "confidence", "uncertainty", "verification_status"}
    if not isinstance(raw, dict) or set(raw) != expected:
        raise AIResponseValidationError("The AI response has missing or unexpected fields.")
    if not isinstance(raw["summary"], str) or not raw["summary"].strip():
        raise AIResponseValidationError("summary must be a non-empty string.")
    if has_unsupported_verification_claim(raw["summary"]):
        raise AIResponseValidationError("The AI response made an unsupported verification claim.")
    if not isinstance(raw["uncertainty"], str):
        raise AIResponseValidationError("uncertainty must be a string.")
    if has_unsupported_verification_claim(raw["uncertainty"]):
        raise AIResponseValidationError("The AI response made an unsupported verification claim.")
    if raw["verification_status"] != "not_assessed_by_ai":
        raise AIResponseValidationError("AI cannot set verification status.")
    try:
        confidence = Confidence(raw["confidence"])
    except (ValueError, TypeError) as exc:
        raise AIResponseValidationError("confidence must be low, medium, or high.") from exc
    if not isinstance(raw["issues"], list):
        raise AIResponseValidationError("issues must be an array.")

    issues: list[IdentifiedIssue] = []
    for item in raw["issues"]:
        issue_keys = {"title", "explanation", "likely_causes", "evidence_references", "suggested_corrections"}
        if not isinstance(item, dict) or set(item) != issue_keys:
            raise AIResponseValidationError("An issue is incomplete or has unexpected fields.")
        if not all(isinstance(item[key], str) and item[key].strip() for key in ("title", "explanation")):
            raise AIResponseValidationError("Issue title and explanation must be non-empty strings.")
        if any(
            has_unsupported_verification_claim(item[key])
            for key in ("title", "explanation")
        ):
            raise AIResponseValidationError("The AI response made an unsupported verification claim.")
        if not _string_list(item["likely_causes"]):
            raise AIResponseValidationError("likely_causes must be an array of strings.")
        if any(has_unsupported_verification_claim(cause) for cause in item["likely_causes"]):
            raise AIResponseValidationError("The AI response made an unsupported verification claim.")
        if not isinstance(item["evidence_references"], list):
            raise AIResponseValidationError("evidence_references must be an array.")

        references: list[EvidenceReference] = []
        for ref in item["evidence_references"]:
            if not isinstance(ref, dict) or set(ref) != {"reference_id", "quote"}:
                raise AIResponseValidationError("An evidence reference is malformed.")
            reference_id, quote = ref["reference_id"], ref["quote"]
            if not isinstance(reference_id, str) or not isinstance(quote, str) or not quote:
                raise AIResponseValidationError("Evidence reference ID and quote must be non-empty strings.")
            if reference_id not in allowed_evidence or quote not in allowed_evidence[reference_id]:
                raise AIResponseValidationError("An evidence reference does not match supplied evidence.")
            references.append(EvidenceReference(reference_id, quote))
        if not references:
            raise AIResponseValidationError("Each identified issue must cite supplied evidence.")

        if not isinstance(item["suggested_corrections"], list):
            raise AIResponseValidationError("suggested_corrections must be an array.")
        corrections: list[CorrectionSuggestion] = []
        for correction in item["suggested_corrections"]:
            if not isinstance(correction, dict) or set(correction) != {"target", "suggested_change", "rationale"}:
                raise AIResponseValidationError("A suggested correction is malformed.")
            values = (correction["target"], correction["suggested_change"], correction["rationale"])
            if not all(isinstance(value, str) and value.strip() for value in values):
                raise AIResponseValidationError("Correction fields must be non-empty strings.")
            if any(has_unsupported_verification_claim(value) for value in values):
                raise AIResponseValidationError("The AI response made an unsupported verification claim.")
            corrections.append(CorrectionSuggestion(*values))
        issues.append(IdentifiedIssue(
            title=item["title"], explanation=item["explanation"],
            likely_causes=tuple(item["likely_causes"]),
            evidence_references=tuple(references), suggested_corrections=tuple(corrections),
        ))
    return AIAnalysis(raw["summary"], tuple(issues), confidence, raw["uncertainty"])
