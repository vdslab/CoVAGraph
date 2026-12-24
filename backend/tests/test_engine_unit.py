from datetime import datetime, timezone
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from app.services.llm import local_tools
from app.services.llm.engine import CoVAGraphAgent
from app.services.llm.hooks import new_turn_state
from app.services.llm.observations import truncate_tool_result as _truncate_tool_result
from app.services.llm.providers.google_genai import (
    GoogleGenAIProvider,
    _is_retryable_error,
)
from app.services.llm.providers.types import (
    FunctionCallData,
    LLMTextPart,
    LLMThinkingPart,
    StreamChunk,
    ToolDefinition,
    UsageData,
)
from app.services.llm.tool_catalog import ToolCatalog
from app.services.llm.tool_executor import ToolOutcome


@pytest.fixture
def mock_agent():
    # Patch the provider factory so no real LLM client is created
    with patch("app.services.llm.providers.factory.build") as mock_factory:
        mock_provider = MagicMock()
        mock_provider.model_name = "test-model"
        mock_factory.return_value = mock_provider
        agent = CoVAGraphAgent(db=None)
    return agent


@pytest.fixture(autouse=True)
def _owns_every_network():
    """The agent here has no database; ownership is tested in test_hooks_guards."""
    with patch(
        "app.services.llm.hooks.builtin.guards._owns_network", return_value=True
    ):
        yield


@pytest.fixture
def mock_queue():
    return AsyncMock()


async def _async_iter(items):
    for item in items:
        yield item


# --- _consume_stream ---


@pytest.mark.asyncio
async def test_consume_stream_text_only(mock_agent, mock_queue):
    """Test consuming a stream that only contains text."""
    stream = _async_iter([StreamChunk(text="Hello"), StreamChunk(text=" World")])

    text, thought, tool_calls, usage, _ = await mock_agent._consume_stream(
        stream, mock_queue
    )

    assert text == "Hello World"
    assert thought == ""
    assert tool_calls == []
    # One message_chunk event per text chunk
    assert mock_queue.put.call_count == 2


@pytest.mark.asyncio
async def test_consume_stream_with_tool_call(mock_agent, mock_queue):
    """Test consuming a stream that has a tool call."""
    fc = FunctionCallData(name="get_network_structure", args={})
    stream = _async_iter(
        [
            StreamChunk(text="I will check."),
            StreamChunk(function_calls=[fc]),
        ]
    )

    text, thought, tool_calls, usage, _ = await mock_agent._consume_stream(
        stream, mock_queue
    )

    assert text == "I will check."
    assert len(tool_calls) == 1
    assert tool_calls[0].name == "get_network_structure"


@pytest.mark.asyncio
async def test_a_response_that_breaks_off_still_counts(mock_agent, mock_queue):
    """The caller gets no usage back, but the tokens were billed."""

    async def broken():
        yield StreamChunk(usage=UsageData(input_tokens=10, output_tokens=5))
        raise RuntimeError("connection lost")

    with pytest.raises(RuntimeError):
        await mock_agent._consume_stream(broken(), mock_queue)
    assert mock_agent.turn_usage.input_tokens == 10
    assert len(mock_agent.turn_usage.calls) == 1


@pytest.mark.asyncio
async def test_consume_stream_accumulates_usage(mock_agent, mock_queue):
    """Usage chunks are summed defensively even if yielded more than once."""
    stream = _async_iter(
        [
            StreamChunk(text="hi", usage=UsageData(input_tokens=10, output_tokens=5)),
            StreamChunk(
                usage=UsageData(input_tokens=1, output_tokens=2, cached_input_tokens=3)
            ),
        ]
    )

    _, _, _, usage, _ = await mock_agent._consume_stream(stream, mock_queue)

    assert usage.input_tokens == 11
    assert usage.output_tokens == 7
    assert usage.cached_input_tokens == 3


# --- stalled intent detection ---
#
# The keyword heuristic that used to live on the agent as
# _check_and_handle_lazy_intent is now the nudge_stalled_intent NO_TOOL_CALLS
# hook. Its own behaviour (including the Japanese patterns the old English-only
# version missed) is covered in tests/test_hooks_guards.py; here we only check
# that the loop honours a continuation request.


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "reasoning",
    [
        "<thought>I will calculate centrality.\n1. Color\n2. Size\n"
        "Decide which channel is appropriate.</thought>",
        ":::thought\nI will calculate centrality.\n1. Color\n2. Size\n"
        "Decide which channel is appropriate.\n:::\n",
    ],
)
async def test_completion_hooks_ignore_reasoning_menus(
    mock_agent, mock_queue, reasoning
):
    mock_agent.provider.generate = MagicMock(
        side_effect=lambda *a, **k: _async_iter([StreamChunk(text="Unexpected retry")])
    )
    final_text, _, _ = await mock_agent._execute_tool_loop(
        initial_stream=_async_iter(
            [StreamChunk(text=reasoning + "Color and size updated.")]
        ),
        history=[],
        all_tools=[],
        queue=mock_queue,
        chat_id=1,
        network_id=1,
        session=None,
    )
    mock_agent.provider.generate.assert_not_called()
    assert "Color and size updated." in final_text


@pytest.mark.asyncio
async def test_reasoning_question_does_not_hide_a_visible_stalled_action(
    mock_agent, mock_queue
):
    mock_agent.provider.generate = MagicMock(
        side_effect=lambda *a, **k: _async_iter([StreamChunk(text="Done.")])
    )
    await mock_agent._execute_tool_loop(
        initial_stream=_async_iter(
            [
                StreamChunk(
                    text="<thought>Which tool should I use?</thought>"
                    "I will calculate centrality now."
                )
            ]
        ),
        history=[],
        all_tools=[],
        queue=mock_queue,
        chat_id=1,
        network_id=1,
        session=None,
    )
    mock_agent.provider.generate.assert_called_once()


@pytest.mark.asyncio
async def test_loop_regenerates_on_a_stalled_intent(mock_agent, mock_queue):
    """An announced-but-unexecuted action must drive one more generate()."""
    history = []
    # Second iteration answers normally, so the turn ends there.
    mock_agent.provider.generate = MagicMock(
        side_effect=lambda *a, **k: _async_iter([StreamChunk(text="Done.")])
    )

    final_text, _log, _usage = await mock_agent._execute_tool_loop(
        initial_stream=_async_iter(
            [StreamChunk(text="I will visualize the network now.")]
        ),
        history=history,
        all_tools=[],
        queue=mock_queue,
        chat_id=1,
        network_id=1,
        session=None,
    )

    assert mock_agent.provider.generate.call_count == 1
    assert "Done." in final_text
    # The nudge is injected as a model turn plus a synthetic user turn.
    assert [m.role for m in history] == ["model", "user"]
    assert "calling the tool" in history[1].parts[0].text


@pytest.mark.asyncio
async def test_loop_grants_only_one_continuation(mock_agent, mock_queue):
    """The nudge must not ping-pong with the model for the whole budget."""
    mock_agent.provider.generate = MagicMock(
        side_effect=lambda *a, **k: _async_iter(
            [StreamChunk(text="I will calculate the centrality now.")]
        )
    )

    turn_state = new_turn_state(10)
    turn_state["network_id"] = 1
    turn_state["language"] = "ja"
    history = []

    await mock_agent._execute_tool_loop(
        initial_stream=_async_iter(
            [StreamChunk(text="I will calculate the centrality now.")]
        ),
        history=history,
        all_tools=[],
        queue=mock_queue,
        chat_id=1,
        network_id=1,
        session=None,
        turn_state=turn_state,
    )

    assert turn_state["continuations_granted"] == 1
    assert mock_agent.provider.generate.call_count == 1
    # The nudge is English; it must not switch the conversation (ADR 0085).
    assert "in Japanese" in history[1].parts[0].text


@pytest.mark.asyncio
async def test_loop_uses_tools_activated_by_search_on_the_next_generation(
    mock_agent, mock_queue
):
    """Every later provider call receives the turn's newly expanded set."""
    catalog = ToolCatalog(
        [
            ToolDefinition("analysis_pagerank", "Calculate PageRank.", {}),
            *local_tools.get_local_tools(),
        ]
    )
    state = new_turn_state(10)
    state["network_id"] = 1
    catalog.initialize_turn(state)
    state["presented_tool_names"] = {"skill_load", "tool_search", "ask_user"}
    calls = [
        _async_iter(
            [
                StreamChunk(
                    function_calls=[
                        FunctionCallData("analysis_pagerank", {}, call_id="run")
                    ]
                )
            ]
        ),
        _async_iter([StreamChunk(text="Done.")]),
    ]
    mock_agent.provider.generate = MagicMock(side_effect=calls)

    with patch(
        "app.services.llm.mcp_client.execute_tool",
        new_callable=AsyncMock,
        return_value={"content": "pagerank saved"},
    ):
        final, _log, _usage = await mock_agent._execute_tool_loop(
            initial_stream=_async_iter(
                [
                    StreamChunk(
                        function_calls=[
                            FunctionCallData(
                                "tool_search",
                                {"query": "analysis_pagerank"},
                                call_id="search",
                            )
                        ]
                    )
                ]
            ),
            history=[],
            all_tools=catalog,
            queue=mock_queue,
            chat_id=1,
            network_id=1,
            session=None,
            turn_state=state,
        )

    exposed_names = [
        tool.name for tool in mock_agent.provider.generate.call_args_list[0].args[1]
    ]
    assert "analysis_pagerank" in exposed_names
    assert mock_agent.provider.generate.call_count == 2
    assert state["preparation_tools_run"] == 1
    assert state["tools_run"] == 1
    assert final.endswith("Done.")


@pytest.mark.asyncio
async def test_loop_does_not_nudge_a_question_to_the_user(mock_agent, mock_queue):
    """Proposing options and waiting is a complete turn, not a stall."""
    mock_agent.provider.generate = MagicMock()

    turn_state = new_turn_state(10)
    turn_state["network_id"] = 1
    text = "I can color by community or by degree. Which would you prefer?"

    final_text, _log, _usage = await mock_agent._execute_tool_loop(
        initial_stream=_async_iter([StreamChunk(text=text)]),
        history=[],
        all_tools=[],
        queue=mock_queue,
        chat_id=1,
        network_id=1,
        session=None,
        turn_state=turn_state,
    )

    mock_agent.provider.generate.assert_not_called()
    assert final_text == text


# --- tool execution ---


@pytest.mark.asyncio
async def test_execute_tools_and_update_history(mock_agent, mock_queue):
    """Tool execution appends model + tool turns and records the step log."""
    mock_agent.tools.run = AsyncMock(
        return_value=({"content": "ok"}, "completed", None)
    )

    fc = FunctionCallData(
        name="test_tool",
        args={"param": 1},
        call_id="call_1",
        thought_signature=b"signature",
    )
    history = []
    turn_state = new_turn_state(10)
    turn_state["network_id"] = 1

    step_log = await mock_agent._execute_tools_and_update_history(
        [fc],
        "Calling tool.",
        "",
        history,
        mock_queue,
        chat_id=1,
        turn_state=turn_state,
        session=None,
    )

    mock_agent.tools.run.assert_called_once()
    assert mock_agent.tools.run.call_args[0][0] == "test_tool"

    assert len(history) == 2
    assert history[0].role == "model"
    assert history[1].role == "tool"

    # tools_run is tallied by the audit POST_TOOL hook, replacing the old
    # loop_context["tools_executed"] flag.
    assert turn_state["tools_run"] == 1
    assert step_log["tool_calls"][0]["name"] == "test_tool"
    assert step_log["tool_calls"][0]["status"] == "completed"
    assert step_log["tool_calls"][0]["call_id"] == "call_1"
    assert step_log["tool_calls"][0]["thought_signature"] == "c2lnbmF0dXJl"


@pytest.mark.asyncio
async def test_same_batch_call_to_an_unshown_tool_runs_when_it_fits_its_schema(
    mock_agent, mock_queue
):
    """A well-formed call to a real tool is not sent back for a search round."""
    schema = {
        "type": "object",
        "properties": {"network_id": {"type": "integer"}},
        "required": ["network_id"],
    }
    catalog = ToolCatalog(
        [
            ToolDefinition("analysis_pagerank", "Calculate PageRank.", schema),
            *local_tools.get_local_tools(),
        ]
    )
    state = new_turn_state(10)
    state["network_id"] = 1
    catalog.initialize_turn(state)
    state["presented_tool_names"] = {"skill_load", "tool_search", "ask_user"}
    calls = [
        FunctionCallData(
            "tool_search", {"query": "analysis_pagerank"}, call_id="search"
        ),
        FunctionCallData("analysis_pagerank", {}, call_id="run"),
    ]

    with patch(
        "app.services.llm.mcp_client.execute_tool",
        new_callable=AsyncMock,
        return_value={"content": "ok"},
    ) as remote:
        result = await mock_agent._execute_tools_and_update_history(
            calls, "", "", [], mock_queue, 1, state, None
        )

    # normalize_network_id fills network_id before the schema check.
    remote.assert_called_once()
    assert [call["status"] for call in result["tool_calls"]] == [
        "completed",
        "completed",
    ]


@pytest.mark.asyncio
async def test_same_batch_analysis_runs_before_ranked_read(mock_agent, mock_queue):
    """A derived metric must exist before a same-batch tool tries to read it."""
    execution_order = []

    async def run_tool(name, args, *_args, **_kwargs):
        execution_order.append(name)
        return ({"content": name}, "completed", None)

    mock_agent.tools.run = AsyncMock(side_effect=run_tool)
    calls = [
        FunctionCallData(
            name="node_get_top_ranked",
            args={"metric": "degree_centrality", "n": 5},
            call_id="read_before",
        ),
        FunctionCallData(
            name="analysis_degree_centrality",
            args={"normalized": True},
            call_id="calculate",
        ),
        FunctionCallData(
            name="node_get_top_ranked",
            args={"metric": "degree_centrality", "n": 5},
            call_id="read_after",
        ),
    ]
    history = []
    turn_state = new_turn_state(10)
    turn_state["network_id"] = 1

    step_log = await mock_agent._execute_tools_and_update_history(
        calls,
        "",
        "",
        history,
        mock_queue,
        chat_id=1,
        turn_state=turn_state,
        session=None,
    )

    assert execution_order == [
        "analysis_degree_centrality",
        "node_get_top_ranked",
        "node_get_top_ranked",
    ]
    assert [call["name"] for call in step_log["tool_calls"]] == execution_order
    # Execution is dependency-safe, while provider history remains in the
    # model's original order so Gemini thought signatures stay valid.
    assert [part.call_id for part in history[1].parts] == [
        "read_before",
        "calculate",
        "read_after",
    ]


@pytest.mark.asyncio
async def test_post_tool_hook_finishes_before_next_tool(mock_agent, mock_queue):
    """Active-network and render hooks take effect before a dependent call."""
    events = []

    async def run_with_events(name, *_args, **_kwargs):
        events.append(f"run:{name}")
        now = datetime.now(timezone.utc)
        return ToolOutcome(name, {"content": name}, "completed", None, now, now)

    async def dispatch_hook(_event, *, tool_name, **_kwargs):
        events.append(f"hook:{tool_name}")

    mock_agent.tools.run_with_events = AsyncMock(side_effect=run_with_events)
    mock_agent.tools.dispatch_hooks = AsyncMock(side_effect=dispatch_hook)
    calls = [
        FunctionCallData(name="layout_spring", args={}, call_id="layout"),
        FunctionCallData(name="visualization_generate", args={}, call_id="render"),
    ]

    await mock_agent._execute_tools_and_update_history(
        calls,
        "",
        "",
        [],
        mock_queue,
        chat_id=1,
        turn_state={"network_id": 1},
        session=None,
    )

    assert events == [
        "run:layout_spring",
        "hook:layout_spring",
        "run:visualization_generate",
        "hook:visualization_generate",
    ]


@pytest.mark.asyncio
async def test_a_denied_tool_is_never_executed(mock_agent, mock_queue):
    """A PRE_TOOL denial must skip the call and hand the reason back as the result."""
    from app.services.llm.hooks import HookEvent, ToolCallDecision, registry

    mock_agent.tools.run = AsyncMock()
    reg_name = "test_denying_hook"
    registry.register(
        HookEvent.PRE_TOOL,
        lambda ctx: ToolCallDecision.deny("not allowed here"),
        priority=1,
        name=reg_name,
    )
    try:
        outcome = await mock_agent.tools.run_with_events(
            "test_tool",
            {"a": 1},
            chat_id=1,
            session=None,
            queue=mock_queue,
            turn_state=new_turn_state(10),
        )
    finally:
        registry._hooks[HookEvent.PRE_TOOL] = [
            r for r in registry._hooks[HookEvent.PRE_TOOL] if r.name != reg_name
        ]

    mock_agent.tools.run.assert_not_called()
    assert outcome.status == "failed"
    assert outcome.result["error"] == "not allowed here"
    assert outcome.result["blocked_by"] == reg_name


@pytest.mark.asyncio
async def test_a_deferred_tool_is_not_recorded_as_a_failure(mock_agent, mock_queue):
    """An unmet prerequisite returns guidance without emitting a failed call."""
    from app.services.llm.hooks import HookEvent, ToolCallDecision, registry

    mock_agent.tools.run = AsyncMock()
    reg_name = "test_deferring_hook"
    registry.register(
        HookEvent.PRE_TOOL,
        lambda ctx: ToolCallDecision.defer("calculate the metric first"),
        priority=1,
        name=reg_name,
    )
    state = new_turn_state(10)
    try:
        outcome = await mock_agent.tools.run_with_events(
            "node_get_top_ranked",
            {"metric": "degree_centrality"},
            chat_id=1,
            session=None,
            queue=mock_queue,
            turn_state=state,
        )
    finally:
        registry._hooks[HookEvent.PRE_TOOL] = [
            item
            for item in registry._hooks[HookEvent.PRE_TOOL]
            if item.name != reg_name
        ]

    mock_agent.tools.run.assert_not_called()
    assert outcome.status == "deferred"
    assert outcome.error is None
    assert outcome.result == {"deferred": True, "reason": "calculate the metric first"}
    assert state["tools_deferred"] == 1
    assert "deferred" in mock_queue.put.call_args_list[-1].args[0]["data"]


@pytest.mark.asyncio
async def test_modified_arguments_are_reported_in_the_result(mock_agent, mock_queue):
    """The model must see what actually ran, not what it asked for."""
    from app.services.llm.hooks import HookEvent, ToolCallDecision, registry

    mock_agent.tools.run = AsyncMock(
        return_value=({"content": "ok"}, "completed", None)
    )
    reg_name = "test_modifying_hook"
    registry.register(
        HookEvent.PRE_TOOL,
        lambda ctx: ToolCallDecision.modify(
            {**ctx.args, "k": 1}, reason="k was clamped"
        ),
        priority=1,
        name=reg_name,
    )
    try:
        outcome = await mock_agent.tools.run_with_events(
            "test_tool",
            {"k": -5},
            chat_id=1,
            session=None,
            queue=mock_queue,
            turn_state=new_turn_state(10),
        )
    finally:
        registry._hooks[HookEvent.PRE_TOOL] = [
            r for r in registry._hooks[HookEvent.PRE_TOOL] if r.name != reg_name
        ]

    assert mock_agent.tools.run.call_args[0][1] == {"k": 1}
    # The note names the responsible hook, so the model can tell an argument
    # correction apart from a value the tool itself chose.
    assert outcome.result["_adjusted_arguments"] == "test_modifying_hook: k was clamped"


@pytest.mark.asyncio
async def test_loop_aborts_when_a_hook_sets_should_abort(mock_agent, mock_queue):
    """Repeated failures end the turn with an explanation."""
    mock_agent.tools.run = AsyncMock(return_value=({"error": "boom"}, "failed", "boom"))
    fc = FunctionCallData(name="test_tool", args={}, call_id="c1")
    mock_agent.provider.generate = MagicMock(
        side_effect=lambda *a, **k: _async_iter([StreamChunk(function_calls=[fc])])
    )

    turn_state = new_turn_state(10)
    turn_state["network_id"] = 1
    turn_state["failure_counts"] = {"test_tool": 99}  # already at the limit

    final_text, _log, _usage = await mock_agent._execute_tool_loop(
        initial_stream=_async_iter([StreamChunk(function_calls=[fc])]),
        history=[],
        all_tools=[],
        queue=mock_queue,
        chat_id=1,
        network_id=1,
        session=None,
        turn_state=turn_state,
    )

    assert turn_state["should_abort"] is True
    assert "I stopped before completing the request" in final_text
    # One iteration only: the abort check runs before the next generate().
    assert turn_state["iteration"] == 1


# --- result truncation ---


def test_truncate_tool_result_limits_long_lists():
    result = {"items": list(range(100)), "nested": [list(range(20))]}
    truncated = _truncate_tool_result(result, max_list_items=15)

    assert len(truncated["items"]) == 16  # 15 items + omission marker
    assert "85 more items not shown to you" in truncated["items"][-1]
    assert len(truncated["nested"][0]) == 16


def test_truncate_tool_result_compacts_visualization_payload_semantically():
    result = {
        "network_id": 42,
        "nodes": [{"id": i, "label": f"Node {i}"} for i in range(34)],
        "links": [{"source": 0, "target": i} for i in range(1, 34)],
        "legend": {"color": {"attribute": "club", "palette": "tableau10"}},
        "reset": ["node_size"],
    }

    compact = _truncate_tool_result(result)

    assert compact == {
        "rendered": True,
        "node_count": 34,
        "link_count": 33,
        "network_id": 42,
        "legend": {"color": {"attribute": "club", "palette": "tableau10"}},
        "reset": ["node_size"],
    }
    assert "nodes" not in compact
    assert "links" not in compact


def test_visualization_compaction_recovers_counts_from_legacy_truncation():
    old_result = {
        "nodes": [{"id": i} for i in range(15)] + ["[19 items omitted for brevity]"],
        "links": [{"source": 0, "target": i} for i in range(15)]
        + ["[63 items omitted for brevity]"],
    }

    compact = _truncate_tool_result(old_result)

    assert compact["node_count"] == 34
    assert compact["link_count"] == 78


# --- retry predicate & retry behavior (Google provider) ---


def test_is_retryable_error():
    """Test the retry predicate."""

    class MockError:
        def __init__(self, code=None, status=None, message=""):
            self.code = code
            self.status = status
            self.message = message

        def __str__(self):
            return self.message

    # True cases
    assert _is_retryable_error(MockError(code=429))
    assert _is_retryable_error(MockError(code=503))
    assert _is_retryable_error(MockError(status="RESOURCE_EXHAUSTED"))
    assert _is_retryable_error(MockError(message="Service Unavailable"))

    # False cases
    assert not _is_retryable_error(MockError(code=400))
    assert not _is_retryable_error(MockError(code=404))
    assert not _is_retryable_error(MockError(message="Syntax Error"))


@pytest.fixture
def mock_google_provider():
    with patch.object(
        GoogleGenAIProvider, "_initialize_client", return_value=MagicMock()
    ):
        provider = GoogleGenAIProvider()
    return provider


@pytest.mark.asyncio
async def test_raw_generate_retry_success(mock_google_provider):
    """Retries on 429 and eventually succeeds."""

    class MockError(Exception):
        def __init__(self, code=None):
            self.code = code

    mock_google_provider.client.aio.models.generate_content_stream = AsyncMock(
        side_effect=[MockError(code=429), "Success"]
    )

    # Patch asyncio.sleep so tenacity's exponential backoff doesn't slow the test
    with patch("asyncio.sleep", new_callable=AsyncMock):
        result = await mock_google_provider._raw_generate([], [], None)

    assert result == "Success"
    assert (
        mock_google_provider.client.aio.models.generate_content_stream.call_count == 2
    )


@pytest.mark.asyncio
async def test_raw_generate_fail_non_retryable(mock_google_provider):
    """Does NOT retry on a non-retryable error."""

    class MockError(Exception):
        def __init__(self, code=None):
            self.code = code

    mock_google_provider.client.aio.models.generate_content_stream = AsyncMock(
        side_effect=[MockError(code=400), "Success"]
    )

    with pytest.raises(MockError):
        await mock_google_provider._raw_generate([], [], None)

    assert (
        mock_google_provider.client.aio.models.generate_content_stream.call_count == 1
    )


@pytest.mark.asyncio
async def test_error_envelope_is_a_failure_not_a_completed_tool(mock_agent):
    with patch(
        "app.services.llm.tool_executor.mcp_client.execute_tool", new_callable=AsyncMock
    ) as execute:
        execute.return_value = {"error": "Unknown attribute"}
        result, status, reason = await mock_agent.tools.run(
            "analysis_test", {}, chat_id=1, session=None
        )
    assert result == {"error": "Unknown attribute"}
    assert status == "failed"
    assert reason == "Unknown attribute"


@pytest.mark.asyncio
@pytest.mark.parametrize("native", [True, False])
async def test_reasoning_reaches_history_in_the_providers_own_form(
    mock_agent, mock_queue, native
):
    """Native thinking is replayed as blocks, never as an in-band thought text."""
    mock_agent.provider.supports_native_thinking = native
    mock_agent.tools.run = AsyncMock(
        return_value=({"content": "ok"}, "completed", None)
    )
    thinking = [LLMThinkingPart(thinking="Plan it.", signature="sig==")]
    history = []
    turn_state = new_turn_state(10)
    turn_state["network_id"] = 1

    await mock_agent._execute_tools_and_update_history(
        [FunctionCallData(name="test_tool", args={}, call_id="call_1")],
        "Calling tool.",
        "Plan it.",
        history,
        mock_queue,
        chat_id=1,
        turn_state=turn_state,
        session=None,
        thinking_parts=thinking if native else None,
    )

    parts = history[0].parts
    texts = [part.text for part in parts if isinstance(part, LLMTextPart)]
    if native:
        assert parts[0] == thinking[0]
        assert texts == ["Calling tool."]
    else:
        assert not any(isinstance(part, LLMThinkingPart) for part in parts)
        assert texts == [":::thought\nPlan it.\n:::\n\nCalling tool."]


@pytest.mark.asyncio
async def test_consume_stream_collects_thinking_parts(mock_agent, mock_queue):
    part = LLMThinkingPart(thinking="Plan", signature="sig")
    stream = _async_iter([StreamChunk(thought="Plan"), StreamChunk(thinking_part=part)])

    _, thought, _, _, parts = await mock_agent._consume_stream(stream, mock_queue)

    assert thought == "Plan"
    assert parts == [part]


@pytest.mark.asyncio
async def test_call_with_unparsable_arguments_is_reported_not_run(
    mock_agent, mock_queue
):
    """The parse error is the tool result; the tool and PRE_TOOL never run."""
    mock_agent.tools.run = AsyncMock()
    history = []
    turn_state = new_turn_state(10)
    turn_state["network_id"] = 1
    call = FunctionCallData(
        name="test_tool",
        args={},
        call_id="call_1",
        args_error="the arguments were not valid JSON: Expecting value at char 5",
    )

    from app.services.llm import hooks as llm_hooks

    with patch.object(
        llm_hooks.registry, "run_pre_tool", new_callable=AsyncMock
    ) as pre_tool:
        step_log = await mock_agent._execute_tools_and_update_history(
            [call], "", "", history, mock_queue, 1, turn_state, None
        )

    mock_agent.tools.run.assert_not_called()
    pre_tool.assert_not_called()
    record = step_log["tool_calls"][0]
    assert record["status"] == "failed"
    assert "not valid JSON" in record["result"]["error"]
    assert "not valid JSON" in history[1].parts[0].response["error"]


@pytest.mark.asyncio
@pytest.mark.parametrize("turn_end_raises", [False, True])
async def test_turn_end_runs_for_a_failed_turn(mock_agent, mock_queue, turn_end_raises):
    """TURN_END is told the turn failed; its own failure never masks the error."""
    from app.services.llm import hooks as llm_hooks

    seen = []

    async def turn_end(ctx):
        seen.append(ctx.error)
        if turn_end_raises:
            raise RuntimeError("hook dispatch broke")

    mock_agent._get_all_tools = AsyncMock(side_effect=ConnectionError("mcp down"))
    with (
        patch.object(
            llm_hooks.registry,
            "run_turn_start",
            new_callable=AsyncMock,
            return_value=[],
        ),
        patch.object(llm_hooks.registry, "run_turn_end", side_effect=turn_end),
        pytest.raises(ConnectionError, match="mcp down"),
    ):
        await mock_agent.process_turn([], mock_queue, chat_id=1, network_id=1)

    assert seen == ["ConnectionError: mcp down"]


@pytest.mark.asyncio
async def test_a_continuation_thought_does_not_glue_onto_the_previous_text(
    mock_agent, mock_queue
):
    """A directive mid-line renders as literal `:::thought` text (chat 311)."""
    mock_agent.provider.generate = MagicMock(
        side_effect=lambda *a, **k: _async_iter(
            [StreamChunk(thought="Now act."), StreamChunk(text="Done.")]
        )
    )
    final_text, _, _ = await mock_agent._execute_tool_loop(
        initial_stream=_async_iter(
            [StreamChunk(text="I will visualize the network now.")]
        ),
        history=[],
        all_tools=[],
        queue=mock_queue,
        chat_id=1,
        network_id=1,
        session=None,
    )
    assert "now.\n\n:::thought\nNow act.\n:::\n\nDone." in final_text


@pytest.mark.asyncio
async def test_missing_group_count_retries_once_without_streaming_estimates(
    mock_agent, mock_queue
):
    state = new_turn_state(10)
    state.update(
        network_id=1,
        language="ja",
        user_text="分類が異なる頂点間の辺は全体の何本中何本？",
    )
    state["executed_calls"] = [
        {"name": "analysis_group_connectivity", "status": "failed", "args": {}}
    ]
    mock_agent.provider.generate = MagicMock(
        return_value=_async_iter([StreamChunk(text="約999本です。")])
    )
    text, _, _ = await mock_agent._execute_tool_loop(
        initial_stream=_async_iter([StreamChunk(text="約888本です。")]),
        history=[],
        all_tools=[ToolDefinition("analysis_group_connectivity", "", {})],
        queue=mock_queue,
        chat_id=1,
        network_id=1,
        session=None,
        turn_state=state,
    )
    assert mock_agent.provider.generate.call_count == 1
    assert "集計" in text
    for guess in ("888", "999"):
        assert guess not in text
        assert guess not in str(mock_queue.put.call_args_list)


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "request_text, calls",
    [
        ("分類が異なる点間の辺を数える方法は？", []),
        (
            "分類が異なる点間の辺は何本？",
            [
                {
                    "name": "analysis_group_connectivity",
                    "status": "completed",
                    "args": {"network_id": 1, "attribute": "category"},
                }
            ],
        ),
    ],
)
async def test_group_count_allows_explanations_and_measured_reports(
    mock_agent, mock_queue, request_text, calls
):
    state = new_turn_state(10)
    state.update(network_id=1, user_text=request_text, executed_calls=calls)
    text, _, _ = await mock_agent._execute_tool_loop(
        initial_stream=_async_iter([StreamChunk(text="結果の読み方です。")]),
        history=[],
        all_tools=[ToolDefinition("analysis_group_connectivity", "", {})],
        queue=mock_queue,
        chat_id=1,
        network_id=1,
        session=None,
        turn_state=state,
    )
    assert text == "結果の読み方です。"
    mock_agent.provider.generate.assert_not_called()


@pytest.mark.asyncio
async def test_the_finish_reason_is_kept_for_the_trace(mock_agent, mock_queue):
    await mock_agent._consume_stream(
        _async_iter([StreamChunk(text="hi"), StreamChunk(finish_reason="STOP")]),
        mock_queue,
    )
    assert mock_agent.finish_reason == "STOP"

    # One response's reason never describes the next.
    await mock_agent._consume_stream(_async_iter([]), mock_queue)
    assert mock_agent.finish_reason is None
