"""Open models on Vertex AI need only the project and its credentials (ADR 0080)."""

import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock, patch

import httpx2
import pytest

from app.services.llm.catalog import get_available_provider_catalog
from app.services.llm.providers.types import LLMMessage, LLMTextPart, ToolDefinition
from app.services.llm.providers.vertex_open_provider import (
    VertexOpenProvider,
    _AccessToken,
)

HISTORY = [LLMMessage("user", [LLMTextPart("hello")])]
TOOLS = [ToolDefinition("t", "d", {"type": "object", "properties": {}})]


@pytest.fixture(autouse=True)
def environment(monkeypatch):
    monkeypatch.setenv("VERTEX_PROJECT_ID", "test-project")
    for name in ("VERTEX_OPEN_MODEL", "VERTEX_OPEN_LOCATION", "LLM_ALLOWED_MODELS"):
        monkeypatch.delenv(name, raising=False)


def _provider(create, model=None):
    provider = VertexOpenProvider(model)
    provider.client = SimpleNamespace(
        chat=SimpleNamespace(completions=SimpleNamespace(create=create))
    )
    return provider


async def _stream(*deltas):
    for delta in deltas:
        choice = SimpleNamespace(delta=SimpleNamespace(**delta), finish_reason=None)
        yield SimpleNamespace(usage=None, choices=[choice])


async def _collect(provider, tools=()):
    return [c async for c in provider.generate(HISTORY, list(tools), "system")]


def _offered():
    with patch("app.services.llm.catalog.list_lmstudio_model_ids", return_value=[]):
        return [provider["id"] for provider in get_available_provider_catalog()]


def test_models_are_offered_once_the_project_is_set(monkeypatch):
    assert "vertex-open" in _offered()
    monkeypatch.setenv("VERTEX_PROJECT_ID", "")
    assert "vertex-open" not in _offered()


def test_uses_the_global_openai_compatible_endpoint():
    with patch("openai.AsyncOpenAI") as client:
        provider = VertexOpenProvider()

    assert client.call_args.kwargs["base_url"] == (
        "https://aiplatform.googleapis.com/v1/projects/test-project"
        "/locations/global/endpoints/openapi"
    )
    assert provider.model_name == "google/gemma-4-26b-a4b-it-maas"


@pytest.mark.asyncio
async def test_reasoning_is_streamed_apart_from_the_answer():
    create = AsyncMock(
        return_value=_stream({"reasoning_content": "hm"}, {"content": "hi"})
    )
    chunks = await _collect(_provider(create), TOOLS)

    assert [chunk.thought for chunk in chunks if chunk.thought] == ["hm"]
    assert [chunk.text for chunk in chunks if chunk.text] == ["hi"]
    sent = create.await_args.kwargs
    assert sent["tool_choice"] == "auto"
    assert sent["extra_body"] == {"chat_template_kwargs": {"enable_thinking": True}}


@pytest.mark.asyncio
async def test_deepseek_is_asked_to_reason():
    create = AsyncMock(return_value=_stream({"content": "hi"}))
    await _collect(_provider(create, "deepseek-ai/deepseek-v4.1-flash-1017-maas"))

    assert create.await_args.kwargs["extra_body"] == {"reasoning_effort": "high"}


@pytest.mark.asyncio
async def test_no_tool_choice_without_tools_and_no_gemma_field_for_others():
    create = AsyncMock(return_value=_stream({"content": "hi"}))
    await _collect(_provider(create, "openai/gpt-oss-120b-maas"))

    assert "tool_choice" not in create.await_args.kwargs
    assert "extra_body" not in create.await_args.kwargs


@pytest.mark.asyncio
async def test_a_model_not_enabled_explains_the_one_step_left():
    from openai import NotFoundError

    response = httpx2.Response(404, request=httpx2.Request("POST", "https://x.test"))
    create = AsyncMock(side_effect=NotFoundError("nope", response=response, body=None))

    with pytest.raises(RuntimeError, match="Model Garden and choose Enable"):
        await _collect(_provider(create))


@pytest.mark.asyncio
async def test_the_token_is_refreshed_only_when_it_expired():
    credentials = Mock(valid=False, token="fresh")
    credentials.refresh.side_effect = lambda _: setattr(credentials, "valid", True)
    token = _AccessToken()

    with patch("google.auth.default", return_value=(credentials, "p")) as default:
        assert await asyncio.gather(token(), token()) == ["fresh", "fresh"]

    default.assert_called_once()
    credentials.refresh.assert_called_once()
