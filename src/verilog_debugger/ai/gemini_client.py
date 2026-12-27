"""Google Gemini implementation of the provider-neutral AI client."""

from __future__ import annotations

import math
import os
from collections.abc import Mapping

try:
    import httpx
except ModuleNotFoundError:  # google-genai 3.x uses its httpx2 dependency
    import httpx2 as httpx
from google import genai
from google.genai import errors as genai_errors
from google.genai import types

from verilog_debugger.ai.client import AIClientError

DEFAULT_MODEL = "gemini-3.5-flash-lite"
DEFAULT_TIMEOUT_SECONDS = 30.0


class GeminiClient:
    """Call Gemini with JSON MIME type and a response JSON Schema."""

    def __init__(self, *, api_key: str, model: str, timeout_seconds: float = DEFAULT_TIMEOUT_SECONDS) -> None:
        if not api_key.strip():
            raise AIClientError("configuration", "GEMINI_API_KEY is not configured.")
        if not model.strip():
            raise AIClientError("configuration", "The Gemini model name cannot be empty.")
        if not math.isfinite(timeout_seconds) or timeout_seconds <= 0:
            raise AIClientError("configuration", "Gemini timeout must be greater than zero.")
        self.model = model
        try:
            self._client = genai.Client(
                api_key=api_key,
                http_options=types.HttpOptions(timeout=round(timeout_seconds * 1000)),
            )
        except Exception as exc:
            raise AIClientError("configuration", f"Could not configure the Gemini client: {exc}") from exc

    @classmethod
    def from_environment(cls, environ: Mapping[str, str] | None = None) -> "GeminiClient":
        """Build a client from GEMINI_API_KEY and optional model/timeout settings."""
        values = os.environ if environ is None else environ
        key = values.get("GEMINI_API_KEY", "").strip()
        if not key:
            raise AIClientError("configuration", "Set GEMINI_API_KEY before using AI analysis.")
        model = values.get("GEMINI_MODEL", DEFAULT_MODEL).strip()
        raw_timeout = values.get("VERILOG_DEBUGGER_AI_TIMEOUT_SECONDS", str(DEFAULT_TIMEOUT_SECONDS))
        try:
            timeout = float(raw_timeout)
        except ValueError as exc:
            raise AIClientError(
                "configuration", "VERILOG_DEBUGGER_AI_TIMEOUT_SECONDS must be numeric."
            ) from exc
        return cls(api_key=key, model=model, timeout_seconds=timeout)

    def complete_json(self, *, instructions: str, input_json: str, schema: Mapping[str, object]) -> str:
        """Request schema-constrained JSON and map SDK failures to stable categories."""
        try:
            response = self._client.models.generate_content(
                model=self.model,
                contents=input_json,
                config=types.GenerateContentConfig(
                    system_instruction=instructions,
                    response_mime_type="application/json",
                    response_json_schema=dict(schema),
                ),
            )
        except genai_errors.APIError as exc:
            code = getattr(exc, "code", None)
            if code in (401, 403):
                raise AIClientError("authentication", "Gemini authentication or API access failed; check GEMINI_API_KEY and project access.") from exc
            if code == 429:
                raise AIClientError("rate_limit", "Gemini free-tier quota or request rate limit was reached.") from exc
            if code in (408, 504):
                raise AIClientError("timeout", "The Gemini request timed out.") from exc
            raise AIClientError("api", f"Gemini returned API status {code!r}.") from exc
        except httpx.TimeoutException as exc:
            raise AIClientError("timeout", "The Gemini request timed out.") from exc
        except httpx.RequestError as exc:
            raise AIClientError("connection", "Could not connect to the Gemini API.") from exc
        except Exception as exc:
            raise AIClientError("api", f"Gemini request failed: {exc}") from exc

        try:
            output_text = response.text
        except Exception as exc:
            raise AIClientError("invalid_response", "Gemini returned a response without readable text.") from exc
        if not isinstance(output_text, str) or not output_text.strip():
            raise AIClientError("invalid_response", "Gemini returned no structured response text.")
        return output_text
