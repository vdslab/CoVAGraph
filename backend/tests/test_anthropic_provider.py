from unittest.mock import AsyncMock, MagicMock

import pytest

from app.services.llm.providers.anthropic_provider import (
    AnthropicProvider,
    ClaudeRefusalError,
)
from app.services.llm.providers.types import (
    LLMFunctionCallPart,
    LLMFunctionResponsePart,
    LLMMessage,
    LLMTextPart,
    LLMThinkingPart,
    ToolDefinition,
)


def _provider(client=None):
    provider = AnthropicProvider.__new__(AnthropicProvider)
    provider.client = client or MagicMock()
    provider.model_name = "claude-sonnet-4-6"
    provider.max_tokens = 4096
    provider.effort = None
    return provider


def test_converts_history_and_preserves_tool_call_ids():
    provider = _provider()
    history = [
        LLMMessage("user", [LLMTextPart("analyse")]),
        LLMMessage(
            "model",
            [
                LLMTextPart("Checking."),
                LLMFunctionCallPart("analysis_degree", {"network_id": 3}, "call_1"),
            ],
        ),
        LLMMessage(
            "tool",
            [LLMFunctionResponsePart("analysis_degree", {"values": [1, 2]}, "call_1")],
        ),
    ]

    messages = provider._to_anthropic_messages(history)

    assert messages[0] == {"role": "user", "content": "analyse"}
    assert messages[1]["role"] == "assistant"
    assert messages[1]["content"][0] == {"type": "text", "text": "Checking."}
    assert messages[1]["content"][1] == {
        "type": "tool_use",
        "id": "call_1",
        "name": "analysis_degree",
        "input": {"network_id": 3},
    }
    assert messages[2]["role"] == "user"
    assert messages[2]["content"][0] == {
        "type": "tool_result",
        "tool_use_id": "call_1",
        "content": '{"values":[1,2]}',
    }


def test_converts_tools_with_an_empty_schema_fallback():
    provider = _provider()
    tools = [
        ToolDefinition(
            name="with_schema",
            description="A test tool",
            parameters={"type": "object", "properties": {"n": {"type": "integer"}}},
        ),
        ToolDefinition(name="no_schema", description="No parameters", parameters={}),
    ]
    anthropic_tools = provider._to_anthropic_tools(tools)
    assert anthropic_tools[0]["input_schema"]["properties"]["n"]["type"] == "integer"
    assert anthropic_tools[1]["input_schema"] == {"type": "object", "properties": {}}


@pytest.mark.parametrize(
    "model, expected",
    [
        (
            "claude-fable-5-2",
            {
                "type": "adaptive",
                "display": "summarized",
                "block_binding": {"prefix_mismatch_behavior": "drop_block"},
            },
        ),
        (
            "claude-opus-5-6",
            {
                "type": "adaptive",
                "display": "summarized",
                "block_binding": {"prefix_mismatch_behavior": "drop_block"},
            },
        ),
        (
            "claude-sonnet-5-6",
            {
                "type": "adaptive",
                "display": "summarized",
                "block_binding": {"prefix_mismatch_behavior": "drop_block"},
            },
        ),
        ("claude-opus-5-5", {"type": "adaptive", "display": "summarized"}),
        ("claude-opus-4-8", {"type": "adaptive", "display": "summarized"}),
        ("claude-sonnet-5", {"type": "adaptive", "display": "summarized"}),
        ("claude-haiku-5-5", {"type": "adaptive", "display": "summarized"}),
        ("claude-haiku-4-5", {"type": "enabled", "budget_tokens": 4095}),
    ],
)
def test_thinking_follows_the_model_generation(model, expected):
    provider = _provider()
    provider.model_name = model
    assert provider._thinking_config() == expected


def _mock_stream(provider, events):
    mock_stream = MagicMock()
    mock_stream.__aenter__ = AsyncMock(return_value=mock_stream)
    mock_stream.__aexit__ = AsyncMock(return_value=None)

    async def event_generator():
        for e in events:
            yield e

    mock_stream.__aiter__ = MagicMock(side_effect=event_generator)
    provider.client.messages.stream = MagicMock(return_value=mock_stream)


@pytest.mark.asyncio
async def test_effort_is_sent_only_to_adaptive_models():
    provider = _provider()
    provider.effort = "high"
    _mock_stream(provider, [])
    async for _ in provider._stream([], [], "prompt"):
        pass
    kwargs = provider.client.messages.stream.call_args.kwargs
    assert kwargs["output_config"] == {"effort": "high"}

    provider.model_name = "claude-haiku-4-5"
    _mock_stream(provider, [])
    async for _ in provider._stream([], [], "prompt"):
        pass
    assert "output_config" not in provider.client.messages.stream.call_args.kwargs


@pytest.mark.parametrize(
    "model", ["claude-fable-5-2", "claude-opus-5-6", "claude-sonnet-5-6"]
)
@pytest.mark.asyncio
async def test_binding_beta_header_is_sent_only_to_prefix_checked_models(model):
    provider = _provider()
    provider.model_name = model
    _mock_stream(provider, [])
    async for _ in provider._stream([], [], "prompt"):
        pass
    kwargs = provider.client.messages.stream.call_args.kwargs
    assert kwargs["extra_headers"] == {
        "anthropic-beta": "thinking-binding-controls-2026-08-01"
    }

    provider.model_name = "claude-opus-5-5"
    _mock_stream(provider, [])
    async for _ in provider._stream([], [], "prompt"):
        pass
    assert "extra_headers" not in provider.client.messages.stream.call_args.kwargs


@pytest.mark.asyncio
async def test_refusal_reports_usage_then_raises():
    from types import SimpleNamespace

    provider = _provider()
    _mock_stream(
        provider,
        [
            SimpleNamespace(
                type="message_start",
                message=SimpleNamespace(usage=SimpleNamespace(input_tokens=7)),
            ),
            SimpleNamespace(
                type="message_delta",
                delta=SimpleNamespace(stop_reason="refusal"),
                usage=SimpleNamespace(output_tokens=3),
            ),
            SimpleNamespace(type="message_stop"),
        ],
    )

    chunks = []
    with pytest.raises(ClaudeRefusalError):
        async for chunk in provider._stream([], [], "prompt"):
            chunks.append(chunk)
    assert chunks[-1].usage.input_tokens == 7
    assert chunks[-1].usage.output_tokens == 3


@pytest.mark.asyncio
async def test_stream_applies_prompt_caching():
    provider = _provider()

    mock_stream = MagicMock()
    mock_stream.__aenter__ = AsyncMock(return_value=mock_stream)
    mock_stream.__aexit__ = AsyncMock(return_value=None)

    async def empty_generator():
        if False:
            yield

    mock_stream.__aiter__ = MagicMock(side_effect=empty_generator)
    provider.client.messages.stream = MagicMock(return_value=mock_stream)

    tools = [
        ToolDefinition(name="t1", description="d1", parameters={"type": "object"}),
        ToolDefinition(name="t2", description="d2", parameters={"type": "object"}),
    ]
    history = [LLMMessage("user", [LLMTextPart("hello")])]

    async for _ in provider._stream(history, tools, "Instruction prompt"):
        pass

    provider.client.messages.stream.assert_called_once()
    call_kwargs = provider.client.messages.stream.call_args.kwargs

    # Check system prompt caching
    system_arg = call_kwargs["system"]
    assert isinstance(system_arg, list)
    assert system_arg[0]["text"] == "Instruction prompt"
    assert system_arg[0]["cache_control"] == {"type": "ephemeral"}

    # Check tools caching: last tool has cache_control
    tools_arg = call_kwargs["tools"]
    assert len(tools_arg) == 2
    assert "cache_control" not in tools_arg[0]
    assert tools_arg[1]["cache_control"] == {"type": "ephemeral"}


@pytest.mark.asyncio
async def test_stream_captures_usage_with_prompt_caching():
    from types import SimpleNamespace

    provider = _provider()

    mock_stream = MagicMock()
    mock_stream.__aenter__ = AsyncMock(return_value=mock_stream)
    mock_stream.__aexit__ = AsyncMock(return_value=None)

    events = [
        SimpleNamespace(
            type="message_start",
            message=SimpleNamespace(
                usage=SimpleNamespace(
                    input_tokens=10,
                    cache_creation_input_tokens=1000,
                    cache_read_input_tokens=500,
                )
            ),
        ),
        SimpleNamespace(
            type="message_delta",
            usage=SimpleNamespace(output_tokens=50),
        ),
        SimpleNamespace(type="message_stop"),
    ]

    async def event_generator():
        for e in events:
            yield e

    mock_stream.__aiter__ = MagicMock(side_effect=event_generator)
    provider.client.messages.stream = MagicMock(return_value=mock_stream)

    chunks = []
    async for chunk in provider._stream([], [], "prompt"):
        chunks.append(chunk)

    usage_chunk = next(c for c in chunks if c.usage is not None)
    # Normalized: input counts cache reads and writes, like the other providers.
    assert usage_chunk.usage.input_tokens == 1510  # 10 + 1000 + 500
    assert usage_chunk.usage.output_tokens == 50
    assert usage_chunk.usage.cached_input_tokens == 500
    assert usage_chunk.usage.cache_write_tokens == 1000


def _event(type_, **fields):
    from types import SimpleNamespace

    return SimpleNamespace(type=type_, **fields)


@pytest.mark.asyncio
async def test_stream_captures_thinking_blocks_with_their_signature():
    from types import SimpleNamespace

    provider = _provider()
    _mock_stream(
        provider,
        [
            _event(
                "content_block_start",
                index=0,
                content_block=SimpleNamespace(
                    type="thinking", thinking="", signature=""
                ),
            ),
            _event(
                "content_block_delta",
                index=0,
                delta=SimpleNamespace(type="thinking_delta", thinking="Plan "),
            ),
            _event(
                "content_block_delta",
                index=0,
                delta=SimpleNamespace(type="thinking_delta", thinking="it."),
            ),
            _event(
                "content_block_delta",
                index=0,
                delta=SimpleNamespace(type="signature_delta", signature="sig=="),
            ),
            _event("content_block_stop", index=0),
            _event(
                "content_block_start",
                index=1,
                content_block=SimpleNamespace(type="redacted_thinking", data="enc"),
            ),
            _event("content_block_stop", index=1),
        ],
    )

    chunks = [chunk async for chunk in provider._stream([], [], "prompt")]

    assert [c.thought for c in chunks if c.thought] == ["Plan ", "it."]
    parts = [c.thinking_part for c in chunks if c.thinking_part]
    assert parts == [
        LLMThinkingPart(thinking="Plan it.", signature="sig=="),
        LLMThinkingPart(redacted_data="enc"),
    ]


def test_thinking_parts_are_replayed_as_thinking_blocks():
    provider = _provider()
    history = [
        LLMMessage("user", [LLMTextPart("analyse")]),
        LLMMessage(
            "model",
            [
                LLMThinkingPart(thinking="Plan it.", signature="sig=="),
                LLMThinkingPart(redacted_data="enc"),
                # Never signed (e.g. a cut-off stream): the API would reject it.
                LLMThinkingPart(thinking="unsigned"),
                LLMTextPart("Checking."),
                LLMFunctionCallPart("analysis_degree", {}, "call_1"),
            ],
        ),
        LLMMessage("tool", [LLMFunctionResponsePart("analysis_degree", {}, "call_1")]),
    ]

    content = provider._to_anthropic_messages(history)[1]["content"]

    assert content[0] == {
        "type": "thinking",
        "thinking": "Plan it.",
        "signature": "sig==",
    }
    assert content[1] == {"type": "redacted_thinking", "data": "enc"}
    assert [block["type"] for block in content[2:]] == ["text", "tool_use"]


@pytest.mark.asyncio
async def test_invalid_tool_input_is_flagged_not_emptied():
    from types import SimpleNamespace

    provider = _provider()
    _mock_stream(
        provider,
        [
            _event(
                "content_block_start",
                index=0,
                content_block=SimpleNamespace(
                    type="tool_use", id="toolu_1", name="analysis_degree"
                ),
            ),
            _event(
                "content_block_delta",
                index=0,
                delta=SimpleNamespace(type="input_json_delta", partial_json='{"n": '),
            ),
            _event("content_block_stop", index=0),
        ],
    )

    chunks = [chunk async for chunk in provider._stream([], [], "prompt")]

    call = chunks[0].function_calls[0]
    assert call.args == {}
    assert "not valid JSON" in call.args_error


def test_missing_tool_use_ids_are_unique_and_match_their_results():
    history = [
        LLMMessage("user", [LLMTextPart("inspect")]),
        LLMMessage(
            "model",
            [
                LLMFunctionCallPart("node_info", {"node": "a"}),
                LLMFunctionCallPart("node_info", {"node": "b"}),
            ],
        ),
        LLMMessage(
            "tool",
            [
                LLMFunctionResponsePart("node_info", {"degree": 1}),
                LLMFunctionResponsePart("node_info", {"degree": 2}),
            ],
        ),
    ]

    messages = _provider()._to_anthropic_messages(history)

    use_ids = [block["id"] for block in messages[1]["content"]]
    result_ids = [block["tool_use_id"] for block in messages[2]["content"]]
    assert len(set(use_ids)) == 2
    assert result_ids == use_ids


@pytest.mark.asyncio
async def test_a_stream_that_breaks_off_reports_its_usage():
    from types import SimpleNamespace

    provider = _provider()

    async def broken():
        usage = SimpleNamespace(input_tokens=7, cache_read_input_tokens=20)
        yield SimpleNamespace(
            type="message_start", message=SimpleNamespace(usage=usage)
        )
        raise RuntimeError("connection lost")

    _mock_stream(provider, [])
    stream = provider.client.messages.stream.return_value
    stream.__aenter__.return_value = broken()
    chunks = []
    with pytest.raises(RuntimeError):
        async for chunk in provider._stream([], [], "prompt"):
            chunks.append(chunk)
    (chunk,) = chunks
    assert chunk.usage.input_tokens == 27 and chunk.usage.cached_input_tokens == 20
