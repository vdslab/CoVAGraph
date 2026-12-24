"""A turn always ends with words, and preparation does not spend its budget.

Chat 280 ran out of rounds on skill_load / tool_search and ended with a row of
tool cards and no reply.
"""

from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from app.services.llm import engine
from app.services.llm.engine import CoVAGraphAgent
from app.services.llm.providers.types import FunctionCallData, StreamChunk
from common import models


@pytest.fixture
def chat(db):
    user = models.User(username="budget-test", hashed_password="unused")
    network = models.Network(name="test")
    db.add_all([user, network])
    db.flush()
    chat = models.Chat(name="test", user_id=user.id, network_id=network.id)
    db.add(chat)
    db.commit()
    return chat


def _stream(*chunks):
    async def gen():
        for chunk in chunks:
            yield chunk

    return gen()


def _calls(name, n, start=0):
    return [
        StreamChunk(
            text="",
            function_calls=[FunctionCallData(name=name, args={"query": f"q{i}"})],
        )
        for i in range(start, start + n)
    ]


def _agent(db, responses):
    with patch("app.services.llm.providers.factory.build", return_value=MagicMock()):
        agent = CoVAGraphAgent(db=db)
    agent.provider.generate = MagicMock(side_effect=[_stream(r) for r in responses])
    return agent


@pytest.mark.asyncio
async def test_exhausted_budget_ends_with_a_closing_report(db, chat):
    with patch.object(engine, "AGENT_MAX_ITERATIONS", 2):
        work = [
            StreamChunk(
                text="",
                function_calls=[
                    FunctionCallData(name="analysis_pagerank", args={"alpha": a})
                ],
            )
            for a in (0.8, 0.85)
        ]
        closing = StreamChunk(text="PageRank を計算しました。次は色分けができます。")
        agent = _agent(db, work[1:] + [closing])
        with patch(
            "app.services.llm.mcp_client.execute_tool",
            new_callable=AsyncMock,
            return_value={"content": "ok"},
        ):
            text, _, _ = await agent._execute_tool_loop(
                _stream(work[0]),
                [],
                [],
                AsyncMock(),
                chat.id,
                chat.network_id,
                None,
                {
                    "network_id": chat.network_id,
                    "language": "ja",
                    **engine.hooks.new_turn_state(2),
                },
            )
    assert "PageRank を計算しました" in text
    prompt = agent.provider.generate.call_args_list[-1].args[0][-1].parts[0].text
    assert prompt.startswith(engine.BUDGET_EXHAUSTED_PROMPT)
    assert "in Japanese" in prompt  # an English prompt must not switch it


def test_preparation_rounds_do_not_count():
    assert engine._is_preparation_step(
        {"tool_calls": [{"name": "skill_load"}, {"name": "tool_search"}]}
    )
    assert engine._is_preparation_step(
        {"tool_calls": [{"name": "layout_spring", "status": "deferred"}]}
    )
    assert not engine._is_preparation_step(
        {"tool_calls": [{"name": "skill_load"}, {"name": "analysis_pagerank"}]}
    )
    assert not engine._is_preparation_step({"tool_calls": []})


async def _run(agent, db, chat, first, budget, result):
    state = {
        "network_id": chat.network_id,
        "language": "ja",
        **engine.hooks.new_turn_state(budget),
    }
    history = []
    queue = AsyncMock()
    with (
        patch.object(engine, "AGENT_MAX_ITERATIONS", budget),
        patch(
            "app.services.llm.mcp_client.execute_tool",
            new_callable=AsyncMock,
            return_value=result,
        ),
    ):
        _, log, _ = await agent._execute_tool_loop(
            _stream(first), history, [], queue, chat.id, chat.network_id, None, state
        )
    return history, log, queue


def _louvain(resolution):
    return StreamChunk(
        text="",
        function_calls=[
            FunctionCallData(
                name="analysis_louvain_communities", args={"resolution": resolution}
            )
        ],
    )


@pytest.mark.asyncio
async def test_the_model_is_told_once_when_two_rounds_are_left(db, chat):
    agent = _agent(
        db, [_louvain(r) for r in (0.5, 1.5, 2.0)] + [StreamChunk(text="報告です。")]
    )
    history, log, _ = await _run(agent, db, chat, _louvain(1.0), 4, {"content": "ok"})
    noticed = [
        "turn_budget" in message.parts[-1].response
        for message in history
        if message.role == "tool"
    ]
    assert noticed == [False, True, False, False]
    assert all("turn_budget" not in s["tool_calls"][0]["result"] for s in log)


@pytest.mark.asyncio
@pytest.mark.parametrize("colored_by", ["louvain_community", "group"])
async def test_exhausted_budget_redraws_what_was_recomputed(db, chat, colored_by):
    network = db.get(models.Network, chat.network_id)
    network.last_node_color_config = {"attribute": colored_by}
    db.commit()
    payload = {"nodes": [{"id": "a"}], "links": []}
    agent = _agent(db, [StreamChunk(text="9個にしました。")])
    with patch(
        "app.services.llm.drawing.fetch", AsyncMock(return_value=payload)
    ) as fetch:
        _, _, queue = await _run(
            agent,
            db,
            chat,
            _louvain(1.0),
            1,
            {"content": "Saved as 'louvain_community'."},
        )
    prompt = agent.provider.generate.call_args_list[-1].args[0][-1].parts[0].text
    stale = colored_by == "louvain_community"
    assert fetch.await_count == stale
    assert ("has been redrawn" in prompt) == stale
    events = [call.args[0]["event"] for call in queue.put.await_args_list]
    assert ("render_update" in events) == stale
    db.refresh(chat)
    assert (chat.visualization_state == payload) == stale
