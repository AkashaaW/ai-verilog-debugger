"""Provider-neutral boundary for structured language-model requests."""

from __future__ import annotations

from typing import Any, Mapping, Protocol


class AIClientError(RuntimeError):
    """Safe, categorized error from client configuration or provider calls."""

    def __init__(self, category: str, message: str) -> None:
        super().__init__(message)
        self.category = category


class StructuredAIClient(Protocol):
    """Minimal interface used by the debugging assistant."""

    def complete_json(self, *, instructions: str, input_json: str, schema: Mapping[str, Any]) -> str:
        """Return a JSON response conforming to the provided schema."""
