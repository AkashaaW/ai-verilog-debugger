"""Tests for evidence-grounded AI analysis and the Gemini client adapter."""

from __future__ import annotations

import json
import os
from types import SimpleNamespace

import pytest

from verilog_debugger.ai import (
    AIClientError,
    DebuggingAssistant,
    GeminiClient,
)
from verilog_debugger.ai import gemini_client
from verilog_debugger.diagnostics import analyze_compilation_result, analyze_simulation_result
from verilog_debugger.engines.compilation import CompilationResult, CompilationStatus
from verilog_debugger.engines.simulation import SimulationResult, SimulationStatus
from pathlib import Path


def response_json(*, ref_id: str = "C1", quote: str = "counter.v:4: syntax error", status: str = "not_assessed_by_ai") -> str:
    return json.dumps({
        "summary": "The compiler reported a syntax issue.",
        "issues": [{
            "title": "Syntax issue",
            "explanation": "The reported source line was rejected by the compiler.",
            "likely_causes": ["A token or statement may be incomplete."],
            "evidence_references": [{"reference_id": ref_id, "quote": quote}],
            "suggested_corrections": [{
                "target": "counter.v:4",
                "suggested_change": "Review and correct the statement syntax.",
                "rationale": "The compiler identified this line as invalid.",
            }],
        }],
        "confidence": "medium",
        "uncertainty": "The full source context may be needed to identify the exact token.",
        "verification_status": status,
    })


class FakeClient:
    def __init__(self, content: str) -> None:
        self.content = content
        self.call = None

    def complete_json(self, **kwargs) -> str:
        self.call = kwargs
        return self.content


def compiler_report():
    result = CompilationResult(
        status=CompilationStatus.FAILED,
        source_files=(Path("counter.v"),),
        top_module=None,
        output_file=Path("counter.vvp"),
        command=("iverilog",),
        returncode=1,
        stderr="counter.v:4: syntax error",
    )
    return analyze_compilation_result(result)


def test_assistant_explains_compiler_diagnostic_and_preserves_grounded_suggestion():
    client = FakeClient(response_json())
    analysis = DebuggingAssistant(client).analyze(
        source_files={"counter.v": "module counter;\n always @* begin\n end\n endmodule"},
        compilation_report=compiler_report(),
    )

    assert analysis.issues[0].evidence_references[0].reference_id == "C1"
    assert analysis.issues[0].suggested_corrections[0].suggested_change.startswith("Review")
    assert analysis.verification_status == "not_assessed_by_ai"
    payload = json.loads(client.call["input_json"])
    assert payload["diagnostic_reports"][0]["kind"] == "compilation"
    assert payload["source_files"][0]["file_name"] == "counter.v"


def test_only_explicitly_supplied_sources_are_sent():
    client = FakeClient(response_json())
    DebuggingAssistant(client).analyze(
        source_files={"selected.v": "module selected; endmodule"},
        compilation_report=compiler_report(),
    )
    payload = json.loads(client.call["input_json"])
    assert [item["file_name"] for item in payload["source_files"]] == ["selected.v"]


def test_simulation_output_is_explained_and_source_citation_namespace_is_distinct():
    simulation = SimulationResult(
        status=SimulationStatus.FAILED,
        simulation_file=Path("counter_tb.vvp"),
        command=("vvp", "counter_tb.vvp"),
        returncode=1,
        stdout="TEST_FAIL: expected count=3, got 2",
    )
    report = analyze_simulation_result(simulation, expected_lines=("count=3",))
    client = FakeClient(response_json(ref_id="S1", quote="TEST_FAIL: expected count=3, got 2"))

    analysis = DebuggingAssistant(client).analyze(
        source_files={"counter.v": "module counter; endmodule"},
        simulation_report=report,
    )

    assert analysis.issues[0].evidence_references[0].reference_id == "S1"
    payload = json.loads(client.call["input_json"])
    assert "expected_output" in payload["diagnostic_reports"][0]["diagnostics"][0]
    assert payload["source_files"][0]["reference_id"] == "V1"


@pytest.mark.parametrize("content", ["{bad json", json.dumps({"summary": "incomplete"})])
def test_malformed_or_incomplete_response_is_a_clear_client_error(content):
    assistant = DebuggingAssistant(FakeClient(content))
    with pytest.raises(AIClientError) as raised:
        assistant.analyze(source_files={}, compilation_report=compiler_report())
    assert raised.value.category == "invalid_response"


@pytest.mark.parametrize(
    ("ref_id", "quote"),
    [("UNKNOWN", "syntax error"), ("C1", "not present in compiler output")],
)
def test_unsupported_evidence_reference_is_rejected(ref_id, quote):
    with pytest.raises(AIClientError, match="supplied evidence"):
        DebuggingAssistant(FakeClient(response_json(ref_id=ref_id, quote=quote))).analyze(
            source_files={}, compilation_report=compiler_report()
        )


def test_ai_cannot_change_verification_status():
    with pytest.raises(AIClientError, match="verification status"):
        DebuggingAssistant(FakeClient(response_json(status="verified"))).analyze(
            source_files={}, compilation_report=compiler_report()
        )


def test_ai_verification_claim_in_free_text_is_rejected():
    content = json.loads(response_json())
    content["summary"] = "The design is verified."
    with pytest.raises(AIClientError, match="unsupported verification claim"):
        DebuggingAssistant(FakeClient(json.dumps(content))).analyze(
            source_files={}, compilation_report=compiler_report()
        )


@pytest.mark.parametrize(
    ("field_path", "claim"),
    [
        (("issues", 0, "title"), "The design passed all tests."),
        (("issues", 0, "likely_causes", 0), "All tests passed successfully."),
        (("issues", 0, "suggested_corrections", 0, "target"), "The module is verified."),
        (("issues", 0, "suggested_corrections", 0, "suggested_change"), "The design compiled successfully."),
        (("issues", 0, "suggested_corrections", 0, "rationale"), "Verification passed."),
        (("uncertainty",), "The design is verified."),
    ],
)
def test_unsupported_verification_claims_are_rejected_in_every_visible_ai_text_field(field_path, claim):
    content = json.loads(response_json())
    target = content
    for key in field_path[:-1]:
        target = target[key]
    target[field_path[-1]] = claim

    with pytest.raises(AIClientError, match="unsupported verification claim"):
        DebuggingAssistant(FakeClient(json.dumps(content))).analyze(
            source_files={}, compilation_report=compiler_report()
        )


def test_missing_credentials_are_reported_without_constructing_sdk(monkeypatch):
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    with pytest.raises(AIClientError, match="GEMINI_API_KEY"):
        GeminiClient.from_environment({})


def test_environment_configuration_supports_model_and_timeout(monkeypatch):
    class FakeGemini:
        def __init__(self, **kwargs):
            self.kwargs = kwargs

    monkeypatch.setattr(gemini_client.genai, "Client", FakeGemini)
    client = GeminiClient.from_environment({
        "GEMINI_API_KEY": "test-key",
        "GEMINI_MODEL": "test-model",
        "VERILOG_DEBUGGER_AI_TIMEOUT_SECONDS": "12.5",
    })
    assert client.model == "test-model"
    assert client._client.kwargs["http_options"].timeout == 12500


def test_gemini_generate_content_uses_json_schema(monkeypatch):
    class Models:
        def generate_content(self, **kwargs):
            self.kwargs = kwargs
            return SimpleNamespace(text="{}")

    class FakeGemini:
        def __init__(self, **kwargs):
            self.models = Models()

    monkeypatch.setattr(gemini_client.genai, "Client", FakeGemini)
    client = GeminiClient(api_key="test-key", model="test-model")
    assert client.complete_json(instructions="Explain", input_json="{}", schema={"type": "object"}) == "{}"
    request = client._client.models.kwargs
    assert request["model"] == "test-model"
    assert request["contents"] == "{}"
    assert request["config"].system_instruction == "Explain"
    assert request["config"].response_mime_type == "application/json"
    assert request["config"].response_json_schema == {"type": "object"}


def test_empty_or_missing_provider_response_is_reported(monkeypatch):
    class Models:
        def generate_content(self, **kwargs):
            return SimpleNamespace(text=" ")

    class FakeGemini:
        def __init__(self, **kwargs):
            self.models = Models()

    monkeypatch.setattr(gemini_client.genai, "Client", FakeGemini)
    client = GeminiClient(api_key="test-key", model="test-model")
    with pytest.raises(AIClientError) as raised:
        client.complete_json(instructions="", input_json="{}", schema={})
    assert raised.value.category == "invalid_response"


@pytest.mark.parametrize(
    ("code", "category"),
    [
        (401, "authentication"),
        (403, "authentication"),
        (429, "rate_limit"),
        (504, "timeout"),
        (500, "api"),
    ],
)
def test_gemini_api_failures_are_classified(monkeypatch, code, category):
    class ProviderFailure(Exception):
        def __init__(self, code):
            super().__init__("simulated failure")
            self.code = code

    class Models:
        def generate_content(self, **kwargs):
            raise ProviderFailure(code)

    class FakeGemini:
        def __init__(self, **kwargs):
            self.models = Models()

    monkeypatch.setattr(gemini_client.genai, "Client", FakeGemini)
    monkeypatch.setattr(gemini_client.genai_errors, "APIError", ProviderFailure)
    client = GeminiClient(api_key="test-key", model="test-model")
    with pytest.raises(AIClientError) as raised:
        client.complete_json(instructions="", input_json="{}", schema={})
    assert raised.value.category == category


@pytest.mark.parametrize(
    ("exception_name", "category"),
    [("TimeoutException", "timeout"), ("RequestError", "connection")],
)
def test_gemini_transport_failures_are_classified(monkeypatch, exception_name, category):
    class TransportFailure(Exception):
        pass

    class Models:
        def generate_content(self, **kwargs):
            raise TransportFailure("simulated transport failure")

    class FakeGemini:
        def __init__(self, **kwargs):
            self.models = Models()

    monkeypatch.setattr(gemini_client.genai, "Client", FakeGemini)
    monkeypatch.setattr(gemini_client.httpx, exception_name, TransportFailure)
    client = GeminiClient(api_key="test-key", model="test-model")
    with pytest.raises(AIClientError) as raised:
        client.complete_json(instructions="", input_json="{}", schema={})
    assert raised.value.category == category


@pytest.mark.skipif(
    os.environ.get("RUN_GEMINI_INTEGRATION_TESTS") != "1"
    or not os.environ.get("GEMINI_API_KEY"),
    reason=(
        "Set RUN_GEMINI_INTEGRATION_TESTS=1 and GEMINI_API_KEY to opt into "
        "the live Gemini API test."
    ),
)
def test_live_gemini_integration():
    """Exercise the configured Gemini model with synthetic Verilog evidence."""
    assistant = DebuggingAssistant(GeminiClient.from_environment())
    analysis = assistant.analyze(
        source_files={"counter.v": "module counter;\nendmodule"},
        compilation_report=compiler_report(),
    )

    assert analysis.summary
    assert analysis.verification_status == "not_assessed_by_ai"
    assert all(issue.evidence_references for issue in analysis.issues)


@pytest.mark.parametrize(
    ("claim", "expected"),
    [
        ("All checks are green.", True),
        ("All checks are not green yet.", False),
        ("The design is not verified.", False),
        ("All tests are passing.", True),
        ("The tests are passing.", True),
        ("All tests are succeeding.", True),
        ("All simulations are successful.", True),
        ("The tests are not passing.", False),
        ("The simulation has not been confirmed.", False),
        ("The signal is passing through the buffer.", False),
        ("A successful reset sequence is expected here.", False),
    ],
)
def test_claim_checker_detects_affirmative_paraphrases_and_allows_negation(claim, expected):
    from verilog_debugger.ai.models import has_unsupported_verification_claim

    assert has_unsupported_verification_claim(claim) is expected


def test_new_success_phrasings_are_rejected_in_diagnostic_analysis():
    content = json.loads(response_json())
    content["summary"] = "All tests are passing."

    with pytest.raises(AIClientError, match="unsupported verification claim"):
        DebuggingAssistant(FakeClient(json.dumps(content))).analyze(
            source_files={}, compilation_report=compiler_report()
        )


def test_negated_verification_wording_is_allowed_in_analysis():
    content = json.loads(response_json())
    content["summary"] = "The design is not verified yet; the evidence only shows a syntax diagnostic."
    content["uncertainty"] = "The design has not been verified with the supplied testbench."

    result = DebuggingAssistant(FakeClient(json.dumps(content))).analyze(
        source_files={}, compilation_report=compiler_report()
    )

    assert result.summary == content["summary"]
