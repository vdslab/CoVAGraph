"""Choosing and building the LLM provider a chat runs on."""

import importlib
import os
from typing import Any, Optional, Tuple

from ..catalog import (
    DEFAULT_PROVIDER,
    allowed_models,
    get_available_provider_catalog,
    resolve_default_model,
)
from .base import LLMProvider

# Imported only when chosen: each provider pulls in its own SDK, and a
# deployment need not install the ones it never uses.
_PROVIDERS = {
    "anthropic": ("anthropic_provider", "AnthropicProvider"),
    "openai": ("openai_provider", "OpenAIProvider"),
    "lmstudio": ("lmstudio_provider", "LMStudioProvider"),
    "vertex-open": ("vertex_open_provider", "VertexOpenProvider"),
    "google": ("google_genai", "GoogleGenAIProvider"),
}


def resolve_provider_name(provider_name: Optional[str] = None) -> str:
    """Resolve a chat's provider pin against the process-wide default."""
    return (provider_name or os.getenv("LLM_PROVIDER") or DEFAULT_PROVIDER).lower()


def resolve_chat_model(chat: Any) -> Tuple[Optional[str], Optional[str]]:
    """The (provider, model) a chat runs on: its own pin, else its owner's default.

    None parts fall through to the environment defaults in `build`. A model is
    only taken together with the provider it was chosen under.
    """
    if getattr(chat, "provider", None):
        return chat.provider, chat.model
    user = getattr(chat, "user", None)
    if user is not None and getattr(user, "default_provider", None):
        return user.default_provider, user.default_model
    return None, None


def build(provider_name: str, model_name: Optional[str] = None) -> LLMProvider:
    """Instantiate a provider by resolved name, optionally pinned to a model."""
    try:
        module_name, class_name = _PROVIDERS[provider_name]
    except KeyError:
        raise ValueError(f"Unsupported LLM provider: {provider_name}") from None
    if allowed_models() is not None:
        model_name = model_name or resolve_default_model(provider_name, [])
        if not any(
            provider["id"] == provider_name and model["id"] == model_name
            for provider in get_available_provider_catalog()
            for model in provider["models"]
        ):
            raise ValueError("Model is unavailable on this server")
    module = importlib.import_module(f"{__package__}.{module_name}")
    return getattr(module, class_name)(model_name=model_name)


def create_provider(
    provider_name: Optional[str] = None, model_name: Optional[str] = None
) -> LLMProvider:
    """Build a provider from a chat's pin, or the default when there is none."""
    return build(resolve_provider_name(provider_name), model_name)
