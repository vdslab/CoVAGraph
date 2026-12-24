"""Each turn's trace kept whole in the database (ADR 0075)."""

import json
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from app.services import agent_turns, turn_service
from app.services.llm import service, trace
from app.services.llm.providers.types import UsageData
from common import models


@pytest.fixture
def trace_dir(tmp_path, monkeypatch):
    monkeypatch.setenv("AGENT_TRACE", "1")
    monkeypatch.setenv("AGENT_TRACE_DIR", str(tmp_path))
    return tmp_path


def _file_events(directory):
    return [
        json.loads(line)
        for path in sorted(directory.glob("*.jsonl"))
        for line in path.read_text().splitlines()
    ]


def test_events_are_whole_while_the_file_is_clipped(trace_dir):
    turn = trace.TurnTrace(chat_id=1)
    long_text = "x" * (trace.TEXT_LIMIT + 50)
    turn.emit("model_response", text=long_text, thought="private reasoning")
    turn.emit("tool", result={"rows": list(range(2000))}, raw_result={"all": 1})

    assert turn.events[0]["text"] == long_text
    assert turn.events[0]["thought"] == "private reasoning"
    assert turn.events[1]["raw_result"] == {"all": 1}

    written = _file_events(trace_dir)
    assert written[0]["text"].endswith("(+50 chars)")
    assert "thought" not in written[0]
    assert isinstance(written[1]["result"], str)
    assert "raw_result" not in written[1]


def test_events_are_kept_with_the_file_turned_off(trace_dir, monkeypatch):
    monkeypatch.setenv("AGENT_TRACE", "0")
    turn = trace.TurnTrace(chat_id=1)
    turn.emit("turn_start", user_text="hi")
    assert [event["event"] for event in turn.events] == ["turn_start"]
    assert _file_events(trace_dir) == []


def test_the_null_trace_keeps_nothing():
    trace.NULL_TRACE.emit("turn_start")
    assert trace.NULL_TRACE.events == []


def _chat(db):
    user = models.User(username="u", hashed_password="x")
    network = models.Network(name="n")
    db.add_all([user, network])
    db.flush()
    chat = models.Chat(name="c", user_id=user.id, network_id=network.id)
    db.add(chat)
    db.flush()
    reply = models.ChatMessage(chat_id=chat.id, role="model", content="done")
    db.add(reply)
    db.commit()
    return chat, reply


def _finished_trace(chat_id, error=None):
    turn = trace.TurnTrace(chat_id=chat_id)
    turn.system_prompt = "You are CoVAGraph."
    turn.provider, turn.model = "google", "m"
    turn.emit("turn_start", user_text="hi")
    turn.emit("turn_end", error=error)
    return turn


def test_a_turn_is_stored_with_its_reply(db):
    chat, reply = _chat(db)
    turn = _finished_trace(chat.id)
    agent_turns.store(db, turn, reply.id)

    row = db.get(models.AgentTurn, turn.turn_id)
    assert row.chat_id == chat.id and row.message_id == reply.id
    assert row.status == "completed"
    assert row.system_prompt == "You are CoVAGraph."
    assert [event["event"] for event in row.events] == ["turn_start", "turn_end"]


@pytest.mark.parametrize(
    "error, message, status",
    [("boom", 1, "failed"), (None, None, "empty"), (None, 1, "completed")],
)
def test_turn_status(error, message, status):
    assert agent_turns.turn_status(_finished_trace(1, error), message) == status


def test_a_turn_that_never_ended_is_failed():
    turn = trace.TurnTrace(chat_id=1)
    turn.emit("turn_start")
    assert agent_turns.turn_status(turn, 1) == "failed"


def test_storing_never_raises():
    db = MagicMock()
    db.commit.side_effect = RuntimeError("db down")
    agent_turns.store(db, _finished_trace(1), 5)
    db.rollback.assert_called_once()


def test_a_turn_without_events_stores_nothing():
    db = MagicMock()
    agent_turns.store(db, trace.TurnTrace(chat_id=1), 5)
    db.add.assert_not_called()


@pytest.mark.asyncio
async def test_the_background_turn_stores_its_trace_after_the_reply():
    async def answer(chat_id, user_message, db, *, trace, **_):
        trace.bind(chat_id, 7)
        trace.emit("turn_start", user_text=user_message)
        trace.emit("turn_end", error=None)
        return "Done", [], UsageData(), "google", "m"

    db = MagicMock()

    def flush():
        for call in db.add.call_args_list:
            call.args[0].id = 41

    db.flush.side_effect = flush
    with (
        patch("app.services.llm.process_chat", side_effect=answer),
        patch("app.services.llm.get_event_queue", AsyncMock(return_value=AsyncMock())),
        patch("app.core.database.SessionLocal", return_value=db),
        patch.object(turn_service, "_maybe_autoname_chat", AsyncMock()),
    ):
        await turn_service.handle_process_background(3, "hi")

    added = [call.args[0] for call in db.add.call_args_list]
    # No usage row: the turn spent no tokens.
    assert [type(row).__name__ for row in added] == ["ChatMessage", "AgentTurn"]
    assert added[-1].chat_id == 3 and added[-1].message_id == 41
    assert added[-1].status == "completed"
    # The reply's transaction, then the turn's own.
    assert db.commit.call_count == 2


@pytest.mark.asyncio
async def test_usage_survives_a_reply_that_cannot_be_stored():
    async def answer(*args, **kwargs):
        return "Done.", [], UsageData(input_tokens=5), "google", "m"

    with (
        patch("app.services.llm.process_chat", side_effect=answer),
        patch("app.services.llm.get_event_queue", AsyncMock(return_value=AsyncMock())),
        patch("app.core.database.SessionLocal", return_value=MagicMock()),
        patch.object(turn_service, "_store_reply", side_effect=RuntimeError("db")),
        patch.object(turn_service, "_report_turn_failure", AsyncMock()),
        patch.object(turn_service, "_record_usage") as record,
    ):
        await turn_service.handle_process_background(3, "hi")
    (_, usage, provider, model, chat_id), _ = record.call_args
    assert (usage.input_tokens, provider, model, chat_id) == (5, "google", "m", 3)


@pytest.mark.asyncio
async def test_a_failed_turn_keeps_the_tools_that_ran(db):
    chat, _ = _chat(db)
    ran = [{"step_type": "tool_execution", "tool_calls": [{"name": "network_info"}]}]

    class FailingAgent:
        provider_name, provider = "google", MagicMock(model_name="m")
        turn_usage = UsageData()

        def __init__(self, *args, **kwargs):
            self.execution_log = []

        async def process_turn(self, **kwargs):
            self.execution_log = ran
            raise RuntimeError("provider down")

    with (
        patch.object(service.engine, "CoVAGraphAgent", FailingAgent),
        patch.object(service.history, "build_history", return_value=[]),
        patch.object(
            service.context, "build_turn_context", AsyncMock(return_value=("", False))
        ),
        patch.object(service.events, "get_event_queue", AsyncMock()),
        patch.object(service.emitters, "emit_progress", AsyncMock()),
        patch.object(service.emitters, "emit_agent_error", AsyncMock()),
    ):
        _, log, *_ = await service.process_chat(chat.id, "hi", db)

    assert log == ran
