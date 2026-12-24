"""Open models served by Vertex AI's managed API (ADR 0080).

Google hosts these models itself, so they need no GPU, no deployment and no key
of their own: the project and credentials already used for Gemini and Claude on
Vertex AI are enough. They speak the OpenAI Chat Completions protocol.
"""

import asyncio
import os
from typing import Any, Dict, Optional

from app.core.logging import get_logger

from .defaults import DEFAULT_VERTEX_OPEN_MODEL
from .openai_provider import OpenAIProvider

logger = get_logger(__name__)

# The listed models are served here; VERTEX_LOCATION may name a region that
# serves Gemini only, so it is not reused.
DEFAULT_LOCATION = "global"
_SCOPES = ["https://www.googleapis.com/auth/cloud-platform"]

# Extra request fields per model. Gemma and DeepSeek answer without reasoning
# unless asked, each in its own way.
_REQUEST_EXTRAS: Dict[str, Dict[str, Any]] = {
    "google/gemma-4-26b-a4b-it-maas": {
        "chat_template_kwargs": {"enable_thinking": True}
    },
    "deepseek-ai/deepseek-v4.1-flash-1017-maas": {"reasoning_effort": "high"},
}


def _base_url(project_id: str, location: str) -> str:
    host = (
        "aiplatform.googleapis.com"
        if location == "global"
        else f"{location}-aiplatform.googleapis.com"
    )
    return (
        f"https://{host}/v1/projects/{project_id}/locations/{location}"
        "/endpoints/openapi"
    )


class _AccessToken:
    """An API key for the OpenAI client that renews itself (tokens last an hour)."""

    def __init__(self) -> None:
        self._credentials: Any = None
        self._lock = asyncio.Lock()

    def _fresh(self) -> str:
        import google.auth
        from google.auth.transport.requests import Request

        if self._credentials is None:
            self._credentials, _ = google.auth.default(scopes=_SCOPES)
        if not self._credentials.valid:
            self._credentials.refresh(Request())
        return self._credentials.token

    async def __call__(self) -> str:
        async with self._lock:
            return await asyncio.to_thread(self._fresh)


class VertexOpenProvider(OpenAIProvider):
    """Vertex AI's OpenAI-compatible endpoint for managed open models."""

    def __init__(self, model_name: Optional[str] = None):
        from openai import AsyncOpenAI

        project_id = (os.getenv("VERTEX_PROJECT_ID") or "").strip()
        if not project_id:
            raise ValueError("Set VERTEX_PROJECT_ID to use open models on Vertex AI.")
        location = os.getenv("VERTEX_OPEN_LOCATION") or DEFAULT_LOCATION
        self.model_name = (
            model_name or os.getenv("VERTEX_OPEN_MODEL") or DEFAULT_VERTEX_OPEN_MODEL
        )
        logger.info("Using Vertex AI open models (Location: %s)", location)
        self.client = AsyncOpenAI(
            base_url=_base_url(project_id, location),
            api_key=_AccessToken(),
            max_retries=5,
        )

    @property
    def supports_native_thinking(self) -> bool:
        # Every listed model streams its reasoning as `reasoning_content`.
        return True

    def _request_options(self, has_tools: bool) -> Dict[str, Any]:
        options: Dict[str, Any] = {}
        if has_tools:
            options["tool_choice"] = "auto"
        extra = _REQUEST_EXTRAS.get(self.model_name)
        if extra:
            options["extra_body"] = extra
        return options

    async def _stream(self, history, tools, system_instruction):
        from openai import NotFoundError, PermissionDeniedError

        try:
            async for chunk in super()._stream(history, tools, system_instruction):
                yield chunk
        except (NotFoundError, PermissionDeniedError) as exc:
            raise RuntimeError(
                f"Vertex AI refused the model '{self.model_name}'. If this project "
                "has never used it, open its card in Model Garden and choose Enable "
                "once; the account also needs the Vertex AI User role. "
                f"Vertex AI said: {exc}"
            ) from exc
