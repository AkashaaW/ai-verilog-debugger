"""AI-assisted testbench proposals, kept separate from execution evidence."""

from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Any

from verilog_debugger.ai.client import AIClientError, StructuredAIClient
from verilog_debugger.ai.models import has_unsupported_verification_claim
from verilog_debugger.verification.models import (
    CaseOrigin,
    ExpectationOrigin,
    ExpectedOutcome,
    SourceFile,
    VerificationCase,
)
from verilog_debugger.verification.validation import validate_case, validate_sources


@dataclass(frozen=True)
class GeneratedTestProposal:
    """Unexecuted AI testbench suggestion with explicit assumptions."""

    case: VerificationCase
    intended_behavior: str
    assumptions: tuple[str, ...]
    uncertainty: str

    @property
    def executed(self) -> bool:
        return False


def test_generation_json_schema() -> dict[str, Any]:
    """Schema for a testbench suggestion; schema does not approve expectations."""
    return {
        "type": "object",
        "properties": {
            "case_id": {"type": "string"},
            "name": {"type": "string"},
            "testbench_filename": {"type": "string"},
            "testbench_source": {"type": "string"},
            "top_module": {"type": "string"},
            "intended_behavior": {"type": "string"},
            "assumptions": {"type": "array", "items": {"type": "string"}},
            "expected_lines": {"type": "array", "items": {"type": "string"}},
            "expected_markers": {"type": "array", "items": {"type": "string"}},
            "uncertainty": {"type": "string"},
        },
        "required": [
            "case_id", "name", "testbench_filename", "testbench_source", "top_module",
            "intended_behavior", "assumptions", "expected_lines", "expected_markers", "uncertainty",
        ],
        "additionalProperties": False,
    }


class TestGenerationAssistant:
    """Use the existing provider-neutral client to propose, never run, tests."""

    __test__ = False

    def __init__(self, client: StructuredAIClient) -> None:
        self._client = client

    def generate(
        self,
        *,
        design_sources: tuple[SourceFile, ...],
        design_context: str = "",
    ) -> GeneratedTestProposal:
        """Request and validate one proposal. All generated expectations stay unapproved."""
        source_errors = validate_sources(design_sources, label="design")
        if source_errors:
            raise ValueError("; ".join(source_errors))
        payload = {
            "design_sources": [
                {"filename": source.filename, "content": source.content}
                for source in design_sources
            ],
            "design_context": design_context,
        }
        response = self._client.complete_json(
            instructions=(
                "Propose one self-checking Verilog testbench for the supplied design. "
                "Use only supplied source and context. State behavior, assumptions, and uncertainty. "
                "Expected outputs are proposals only and must never be described as verified. "
                "Return the requested JSON fields exactly."
            ),
            input_json=json.dumps(payload, ensure_ascii=False),
            schema=test_generation_json_schema(),
        )
        try:
            raw = json.loads(response)
            required = set(test_generation_json_schema()["required"])
            if not isinstance(raw, dict) or set(raw) != required:
                raise ValueError("The AI test proposal has missing or unexpected fields.")
            strings = ("case_id", "name", "testbench_filename", "testbench_source", "top_module", "intended_behavior", "uncertainty")
            if any(not isinstance(raw[key], str) or not raw[key].strip() for key in strings):
                raise ValueError("AI test proposal text fields must be non-empty strings.")
            if any(not isinstance(raw[key], list) or any(not isinstance(item, str) for item in raw[key]) for key in ("assumptions", "expected_lines", "expected_markers")):
                raise ValueError("AI assumptions and expected outputs must be arrays of strings.")
            visible_text = (
                *(raw[key] for key in strings),
                *raw["assumptions"],
                *raw["expected_lines"],
                *raw["expected_markers"],
            )
            if any(has_unsupported_verification_claim(value) for value in visible_text):
                raise ValueError("AI test proposal contains an unsupported verification claim.")
            expected = None
            if raw["expected_lines"] or raw["expected_markers"]:
                expected = ExpectedOutcome(
                    ExpectationOrigin.AI_PROPOSED,
                    tuple(raw["expected_lines"]),
                    tuple(raw["expected_markers"]),
                )
            case = VerificationCase(
                case_id=raw["case_id"],
                name=raw["name"],
                testbench_sources=(SourceFile(raw["testbench_filename"], raw["testbench_source"]),),
                top_module=raw["top_module"],
                origin=CaseOrigin.AI_PROPOSED,
                expected=expected,
            )
            errors = validate_case(case)
            if errors:
                raise ValueError("; ".join(errors))
            return GeneratedTestProposal(case, raw["intended_behavior"], tuple(raw["assumptions"]), raw["uncertainty"])
        except (json.JSONDecodeError, KeyError, TypeError, ValueError) as exc:
            raise AIClientError("invalid_response", f"Invalid AI test proposal: {exc}") from exc

