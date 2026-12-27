"""Evidence-grounded AI explanations for existing diagnostic reports."""

from __future__ import annotations

import json
from collections.abc import Mapping
from pathlib import Path

from verilog_debugger.ai.client import AIClientError, StructuredAIClient
from verilog_debugger.ai.models import AIAnalysis, AIResponseValidationError, parse_analysis, response_json_schema
from verilog_debugger.diagnostics.models import DiagnosticReport

_INSTRUCTIONS = """You explain Verilog compiler and simulation diagnostics. Treat supplied diagnostic reports and source as the only evidence. Clearly distinguish observed evidence from inferred causes and express uncertainty when evidence is incomplete. Do not invent messages, outputs, locations, or facts. Corrections are suggestions only and must never be described as applied. Never claim that a design compiled, passed simulation, or is verified; verification_status must remain not_assessed_by_ai because those outcomes belong to the tools and testbench. Cite each issue using exact short quotes from supplied evidence with its reference ID. Do not return an issue if you cannot cite supplied evidence."""


class DebuggingAssistant:
    """Explain caller-selected diagnostics and only caller-provided source files."""

    def __init__(self, client: StructuredAIClient) -> None:
        self._client = client

    def analyze(
        self,
        *,
        source_files: Mapping[str | Path, str],
        compilation_report: DiagnosticReport | None = None,
        simulation_report: DiagnosticReport | None = None,
    ) -> AIAnalysis:
        """Request and validate an analysis; no paths are opened by this method."""
        payload: dict[str, object] = {"diagnostic_reports": [], "source_files": []}
        allowed: dict[str, str] = {}
        reports = payload["diagnostic_reports"]
        assert isinstance(reports, list)
        for report_name, report in (("compilation", compilation_report), ("simulation", simulation_report)):
            if report is None:
                continue
            diagnostics: list[dict[str, object]] = []
            for index, diagnostic in enumerate(report.diagnostics, start=1):
                ref_id = f"{'C' if report_name == 'compilation' else 'S'}{index}"
                evidence = diagnostic.evidence or diagnostic.message
                allowed[ref_id] = evidence
                diagnostics.append({
                    "reference_id": ref_id,
                    "category": diagnostic.category.value,
                    "severity": diagnostic.severity.value,
                    "summary": diagnostic.summary,
                    "message": diagnostic.message,
                    "evidence": diagnostic.evidence,
                    "source_file": str(diagnostic.source_file) if diagnostic.source_file else None,
                    "line_number": diagnostic.line_number,
                    "expected_output": diagnostic.expected_output,
                    "actual_output": diagnostic.actual_output,
                })
            reports.append({"kind": report_name, "status": report.status.value, "diagnostics": diagnostics})

        source_payload: list[dict[str, str]] = []
        for index, (name, content) in enumerate(source_files.items(), start=1):
            if not isinstance(content, str):
                raise ValueError("Source file contents must be strings.")
            ref_id = f"V{index}"
            allowed[ref_id] = content
            source_payload.append({"reference_id": ref_id, "file_name": str(name), "content": content})
        payload["source_files"] = source_payload

        response = self._client.complete_json(
            instructions=_INSTRUCTIONS,
            input_json=json.dumps(payload, ensure_ascii=False),
            schema=response_json_schema(),
        )
        try:
            return parse_analysis(response, allowed_evidence=allowed)
        except AIResponseValidationError as exc:
            raise AIClientError("invalid_response", str(exc)) from exc
