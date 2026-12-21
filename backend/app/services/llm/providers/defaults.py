"""Shared provider model defaults used by adapters and the frontend catalog."""

from datetime import date, datetime, timezone
from typing import Dict, Optional, Tuple

# Same Vertex AI rate as Gemini 3.8 Flash, one generation newer (ADR 0063).
DEFAULT_GEMINI_MODEL = "gemini-helium"
DEFAULT_CLAUDE_MODEL = "claude-opus-5-5"
DEFAULT_OPENAI_MODEL = "gpt-5.6-sol"
DEFAULT_VERTEX_OPEN_MODEL = "google/gemma-4-26b-a4b-it-maas"

# Gemini models that are retired or retiring: model id -> (successor, first day
# it is no longer served). Requests and prices switch to the successor from
# that day, so chats pinned to a retired model keep working (ADR 0050). None of
# them is offered in the catalog. Gemini 2.5 Pro and Flash still answered on
# Vertex AI on 2026-11-27; Google reroutes them on 2026-12-01.
RETIRED_GEMINI_MODELS: Dict[str, Tuple[str, date]] = {
    "gemini-2.5-pro": ("gemini-3.8-flash", date(2026, 12, 1)),
    "gemini-2.5-flash": ("gemini-3.5-flash-lite", date(2026, 12, 1)),
    "gemini-2.5-flash-lite": ("gemini-3.5-flash-lite", date(2026, 10, 20)),
    "gemini-3.6-flash": ("gemini-3.8-flash", date(2026, 11, 19)),
}


def resolve_retired_gemini_model(model: str, on: Optional[date] = None) -> str:
    """The model actually served for `model` on `on` (default: today, UTC)."""
    retired = RETIRED_GEMINI_MODELS.get(model)
    if retired is None:
        return model
    successor, since = retired
    on = on or datetime.now(timezone.utc).date()
    return successor if on >= since else model
