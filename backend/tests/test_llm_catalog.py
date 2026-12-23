from unittest.mock import patch

from app.services.llm.catalog import get_available_provider_catalog


def _provider_ids():
    with patch("app.services.llm.catalog.list_lmstudio_model_ids", return_value=[]):
        return [provider["id"] for provider in get_available_provider_catalog()]


def test_openai_is_hidden_without_api_key(monkeypatch):
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)

    assert "openai" not in _provider_ids()


def test_openai_is_hidden_with_blank_api_key(monkeypatch):
    monkeypatch.setenv("OPENAI_API_KEY", "   ")

    assert "openai" not in _provider_ids()


def test_openai_is_available_with_api_key(monkeypatch):
    monkeypatch.setenv("OPENAI_API_KEY", "test-key")

    assert "openai" in _provider_ids()


def test_other_providers_are_not_affected(monkeypatch):
    monkeypatch.delenv("VERTEX_PROJECT_ID", raising=False)
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    monkeypatch.delenv("LM_STUDIO_MODEL", raising=False)

    assert _provider_ids() == ["google", "anthropic"]


def test_lmstudio_is_hidden_when_server_has_no_models():
    with patch("app.services.llm.catalog.list_lmstudio_model_ids", return_value=[]):
        assert "lmstudio" not in [
            provider["id"] for provider in get_available_provider_catalog()
        ]


def test_lmstudio_uses_discovered_models(monkeypatch):
    monkeypatch.setenv("LLM_PROVIDER", "lmstudio")
    monkeypatch.setenv("LM_STUDIO_MODEL", "qwen/qwen3-8b")

    with patch(
        "app.services.llm.catalog.list_lmstudio_model_ids",
        return_value=["qwen/qwen3-8b", "openai/gpt-oss-20b"],
    ):
        providers = get_available_provider_catalog()
    lmstudio = next(provider for provider in providers if provider["id"] == "lmstudio")

    assert lmstudio == {
        "id": "lmstudio",
        "label": "LM Studio (Local)",
        "models": [
            {
                "id": "qwen/qwen3-8b",
                "label": "qwen/qwen3-8b",
                "default": True,
            },
            {
                "id": "openai/gpt-oss-20b",
                "label": "openai/gpt-oss-20b",
                "default": False,
            },
        ],
    }


def test_google_is_the_default_when_provider_is_not_configured(monkeypatch):
    monkeypatch.delenv("LLM_PROVIDER", raising=False)
    monkeypatch.delenv("GEMINI_MODEL", raising=False)

    with patch("app.services.llm.catalog.list_lmstudio_model_ids", return_value=[]):
        providers = get_available_provider_catalog()

    defaults = [
        (provider["id"], model["id"])
        for provider in providers
        for model in provider["models"]
        if model["default"]
    ]
    assert defaults == [("google", "gemini-helium")]


def test_lmstudio_first_model_is_default_when_not_explicitly_configured(monkeypatch):
    monkeypatch.setenv("LLM_PROVIDER", "lmstudio")
    monkeypatch.delenv("LM_STUDIO_MODEL", raising=False)

    with patch(
        "app.services.llm.catalog.list_lmstudio_model_ids",
        return_value=["first-model", "second-model"],
    ):
        providers = get_available_provider_catalog()

    lmstudio = next(provider for provider in providers if provider["id"] == "lmstudio")
    assert [model["default"] for model in lmstudio["models"]] == [True, False]


def test_every_catalog_model_has_a_price():
    from app.services.llm.catalog import PROVIDER_CATALOG
    from app.services.llm.pricing import MODEL_PRICING

    unpriced = [
        model["id"]
        for provider in PROVIDER_CATALOG
        for model in provider["models"]
        if model["id"] not in MODEL_PRICING
    ]
    assert unpriced == []


def test_every_provider_default_is_in_the_catalog():
    from app.services.llm.catalog import PROVIDER_CATALOG, PROVIDER_MODEL_DEFAULTS

    listed = {
        provider["id"]: {model["id"] for model in provider["models"]}
        for provider in PROVIDER_CATALOG
    }
    for provider_id, (_, default_model) in PROVIDER_MODEL_DEFAULTS.items():
        assert default_model in listed[provider_id]


def test_restricted_catalog_and_direct_model_selection(monkeypatch):
    import pytest

    from app.services.llm.providers.factory import build

    monkeypatch.setenv("LLM_ALLOWED_MODELS", "gemini-4-hydrogen")
    monkeypatch.setenv("LLM_PROVIDER", "google")
    monkeypatch.setenv("GEMINI_MODEL", "gemini-4-hydrogen")
    with patch("app.services.llm.catalog.list_lmstudio_model_ids", return_value=[]):
        catalog = get_available_provider_catalog()
        assert [provider["id"] for provider in catalog] == ["google"]
        assert [model["id"] for model in catalog[0]["models"]] == ["gemini-4-hydrogen"]
        assert catalog[0]["models"][0]["default"]
        with pytest.raises(ValueError, match="unavailable"):
            build("google", "gemini-4-argon")
        monkeypatch.setenv("LLM_ALLOWED_MODELS", "")
        assert get_available_provider_catalog() == []
        with pytest.raises(ValueError, match="unavailable"):
            build("google")
