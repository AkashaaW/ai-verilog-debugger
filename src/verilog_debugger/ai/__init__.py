"""AI-assisted explanations of tool-produced Verilog diagnostics."""

from verilog_debugger.ai.assistant import DebuggingAssistant
from verilog_debugger.ai.client import AIClientError, StructuredAIClient
from verilog_debugger.ai.models import (
    AIAnalysis,
    AIResponseValidationError,
    Confidence,
    CorrectionSuggestion,
    EvidenceReference,
    IdentifiedIssue,
)
from verilog_debugger.ai.gemini_client import GeminiClient

__all__ = [
    "AIAnalysis", "AIClientError", "AIResponseValidationError", "Confidence",
    "CorrectionSuggestion", "DebuggingAssistant", "EvidenceReference",
    "IdentifiedIssue", "GeminiClient", "StructuredAIClient",
]
