"""Provider/model options exposed to the frontend for per-chat selection.

Every model id here must have a rate in pricing.py's MODEL_PRICING
(tests/test_llm_catalog.py checks it), and each provider's default from
providers/defaults.py must be listed. Models are kept after a newer one ships,
because chats stay pinned to the model they started with (ADR 0043), until
the provider stops serving them: a retired Gemini model is dropped here and
read as its successor (RETIRED_GEMINI_MODELS, ADR 0050). LM Studio
is added dynamically because its model id is chosen by the user in LM Studio
rather than by this application.
"""

import os
from typing import Any, Dict, List

from sqlalchemy.orm import Session

from common.models import ModelPolicy

from .providers.defaults import (
    DEFAULT_CLAUDE_MODEL,
    DEFAULT_GEMINI_MODEL,
    DEFAULT_OPENAI_MODEL,
    DEFAULT_VERTEX_OPEN_MODEL,
)
from .providers.lmstudio_provider import list_lmstudio_model_ids

PROVIDER_CATALOG: List[Dict[str, Any]] = [
    {
        "id": "google",
        "label": "Google Gemini",
        "models": [
            {"id": "gemini-helium", "label": "Gemini Helium"},
            {"id": "gemini-4-hydrogen", "label": "Gemini 4 Hydrogen"},
            {"id": "gemini-3.8-flash", "label": "Gemini 3.8 Flash"},
            {"id": "gemini-4-carbon", "label": "Gemini 4 Carbon"},
            {"id": "gemini-4-argon", "label": "Gemini 4 Argon"},
            {"id": "gemini-4-neon", "label": "Gemini 4 Neon (Preview)"},
            {"id": "gemini-3.1-pro-preview", "label": "Gemini 3.1 Pro (Preview)"},
            {"id": "gemini-3.5-flash-lite", "label": "Gemini 3.5 Flash-Lite"},
            {"id": "gemini-3.1-flash-lite", "label": "Gemini 3.1 Flash-Lite"},
        ],
    },
    {
        "id": "anthropic",
        "label": "Anthropic Claude",
        "models": [
            {"id": "claude-fable-5-2", "label": "Claude Fable 5.2"},
            {"id": "claude-opus-5-6", "label": "Claude Opus 5.6"},
            {"id": "claude-sonnet-5-6", "label": "Claude Sonnet 5.6"},
            {"id": "claude-opus-5-5", "label": "Claude Opus 5.5"},
            {"id": "claude-sonnet-5-5", "label": "Claude Sonnet 5.5"},
            {"id": "claude-haiku-5-5", "label": "Claude Haiku 5.5"},
            {"id": "claude-opus-5", "label": "Claude Opus 5"},
            {"id": "claude-opus-4-8", "label": "Claude Opus 4.8"},
            {"id": "claude-sonnet-5", "label": "Claude Sonnet 5"},
            {"id": "claude-haiku-4-5", "label": "Claude Haiku 4.5"},
        ],
    },
    {
        "id": "openai",
        "label": "OpenAI ChatGPT",
        "models": [
            {"id": "gpt-5.6-sol", "label": "GPT-5.6 Sol"},
            {"id": "gpt-6.1-sol", "label": "GPT-6.1 Sol"},
            {"id": "gpt-6.1-terra", "label": "GPT-6.1 Terra"},
            {"id": "gpt-6-luna", "label": "GPT-6 Luna"},
            {"id": "gpt-5.6-terra", "label": "GPT-5.6 Terra"},
            {"id": "gpt-5.6-luna", "label": "GPT-5.6 Luna"},
        ],
    },
    {
        # Shown whenever Vertex AI is configured, like Claude (ADR 0080).
        "id": "vertex-open",
        "label": "Open models (Vertex AI)",
        "models": [
            {"id": "google/gemma-4-26b-a4b-it-maas", "label": "Gemma 4 26B"},
            {"id": "openai/gpt-oss-120b-maas", "label": "gpt-oss 120B"},
            {"id": "zai-org/glm-5.2-maas", "label": "GLM 5.2"},
            {
                "id": "deepseek-ai/deepseek-v4.1-flash-1017-maas",
                "label": "DeepSeek V4.1 Flash 1017 (Preview)",
            },
        ],
    },
]

DEFAULT_PROVIDER = "google"

PROVIDER_MODEL_DEFAULTS = {
    "google": ("GEMINI_MODEL", DEFAULT_GEMINI_MODEL),
    "anthropic": ("CLAUDE_MODEL", DEFAULT_CLAUDE_MODEL),
    "openai": ("OPENAI_MODEL", DEFAULT_OPENAI_MODEL),
    "vertex-open": ("VERTEX_OPEN_MODEL", DEFAULT_VERTEX_OPEN_MODEL),
}


def resolve_default_provider() -> str:
    """Return the process-wide provider used by chats without a provider pin."""
    configured = (os.getenv("LLM_PROVIDER") or "").strip().lower()
    return configured or DEFAULT_PROVIDER


def resolve_default_model(provider_id: str, lmstudio_models: List[str]) -> str:
    """Resolve the model an unpinned chat will actually use for a provider."""
    if provider_id == "lmstudio":
        configured = (os.getenv("LM_STUDIO_MODEL") or "").strip()
        return configured or (lmstudio_models[0] if lmstudio_models else "")

    provider_default = PROVIDER_MODEL_DEFAULTS.get(provider_id)
    if provider_default is None:
        return ""
    env_name, fallback = provider_default
    return (os.getenv(env_name) or "").strip() or fallback


def is_provider_available(provider_id: str) -> bool:
    """Return whether the provider has the credentials required to be used."""
    if provider_id == "openai":
        return bool((os.getenv("OPENAI_API_KEY") or "").strip())
    if provider_id == "vertex-open":
        return bool((os.getenv("VERTEX_PROJECT_ID") or "").strip())
    if provider_id == "lmstudio":
        return bool(list_lmstudio_model_ids())
    return True


def allowed_models() -> set[str] | None:
    """Unset permits all models. An explicitly empty list denies all."""
    value = os.getenv("LLM_ALLOWED_MODELS")
    if value is None:
        return None
    return {item.strip() for item in value.split(",") if item.strip()}


def read_policy(db):
    if isinstance(db, Session):
        return db.get(ModelPolicy, 1, populate_existing=True)
    return None


def get_available_provider_catalog(
    policy=None, *, include_disabled=False
) -> List[Dict[str, Any]]:
    """Return only providers that are usable in the current environment."""
    lmstudio_models = list_lmstudio_model_ids()
    providers = [
        provider
        for provider in PROVIDER_CATALOG
        if is_provider_available(provider["id"])
    ]
    if lmstudio_models:
        providers.append(
            {
                "id": "lmstudio",
                "label": "LM Studio (Local)",
                "models": [
                    {"id": model_id, "label": model_id} for model_id in lmstudio_models
                ],
            }
        )

    allowed = allowed_models()
    default_provider = resolve_default_provider()
    default_model = resolve_default_model(default_provider, lmstudio_models)
    if policy:
        default_provider, default_model = policy.provider, policy.model

    result = []
    for provider in providers:
        pid = provider["id"]
        entries = []
        for item in provider["models"]:
            mid = item["id"]
            enabled = (
                [pid, mid] in policy.allowed
                if policy
                else allowed is None or mid in allowed
            )
            if enabled or include_disabled:
                entry = {
                    **item,
                    "default": (pid, mid) == (default_provider, default_model),
                }
                if include_disabled:
                    entry["enabled"] = enabled
                entries.append(entry)
        if entries:
            result.append({**provider, "models": entries})
    return result


def check_model(provider, model, policy=None):
    """Validate the effective pair at execution, including old chat pins."""
    if policy is None and allowed_models() is None:
        return model
    model = model or resolve_default_model(provider, [])
    permitted = (
        [provider, model] in policy.allowed if policy else model in allowed_models()
    )
    if provider == "lmstudio":
        supported = model in list_lmstudio_model_ids()
    else:
        supported = is_provider_available(provider) and any(
            p["id"] == provider and m["id"] == model
            for p in PROVIDER_CATALOG
            for m in p["models"]
        )
    if not permitted or not supported:
        raise ValueError(
            "Model is unavailable. Select another model in this chat or Settings."
        )
    return model
