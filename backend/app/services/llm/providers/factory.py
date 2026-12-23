"""Choosing and building the LLM provider a chat runs on."""

import importlib
import os
from typing import Any, Optional, Tuple

from ..catalog import DEFAULT_PROVIDER, check_model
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

    Unpinned chats follow the server default chosen in the engine. A model is
    only taken together with the provider it was chosen under.
    """
    if getattr(chat, "provider", None):
        return chat.provider, chat.model
    user = getattr(chat, "user", None)
    if user is not None and getattr(user, "default_provider", None):
        return user.default_provider, user.default_model
    return None, None


def build(
    provider_name: str, model_name: Optional[str] = None, *, policy=None
) -> LLMProvider:
    """Instantiate a provider by resolved name, optionally pinned to a model."""
    if provider_name not in _PROVIDERS:
        raise ValueError(f"Unsupported LLM provider: {provider_name}") from None
    model_name = check_model(provider_name, model_name, policy)
    return instantiate(provider_name, model_name)


def instantiate(provider_name, model_name):
    """Construct a validated model or an explicit administrator probe."""
    module_name, class_name = _PROVIDERS[provider_name]
    module = importlib.import_module(f"{__package__}.{module_name}")
    return getattr(module, class_name)(model_name=model_name)


def create_provider(
    provider_name: Optional[str] = None, model_name: Optional[str] = None
) -> LLMProvider:
    """Build a provider from a chat's pin, or the default when there is none."""
    return build(resolve_provider_name(provider_name), model_name)
