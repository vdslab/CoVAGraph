"""Detailed usage as a download (ADR 0065)."""

import pytest
from test_parameter_tuning import chat  # noqa: F401
from test_user_settings import _bearer, _register

from app.services import usage_export
from common import models

CALLS = [
    {"input_tokens": 1000, "output_tokens": 100, "cached_input_tokens": 0},
    {"input_tokens": 3000, "output_tokens": 200, "cached_input_tokens": 1000},
]


def _turn(db, chat):  # noqa: F811
    request = models.ChatMessage(chat_id=chat.id, role="user", content="次数で絞って")
    db.add(request)
    db.flush()
    reply = models.ChatMessage(chat_id=chat.id, role="assistant", content="絞りました")
    db.add(reply)
    db.flush()
    db.add(
        models.ToolExecution(
            message_id=reply.id,
            tool_name="visualization_set_filter",
            status="completed",
        )
    )
    db.add(
        models.LlmUsage(
            message_id=reply.id,
            chat_id=chat.id,
            user_id=chat.user_id,
            provider="google",
            model="gemini-3.8-flash",
            input_tokens=4000,
            output_tokens=300,
            cached_input_tokens=1000,
            iteration_count=2,
            calls=CALLS,
            estimated_cost_usd=0.01,
        )
    )
    db.commit()
    return reply


def test_export_has_each_call_the_request_and_the_tools(db, chat):  # noqa: F811
    reply = _turn(db, chat)
    data = usage_export.export(db, chat.user_id, chat_id=chat.id)

    assert data["format_version"] == usage_export.FORMAT_VERSION
    assert data["totals"]["input_tokens"] == 4000
    assert list(data["by_model"]) == ["google/gemini-3.8-flash"]
    [entry] = data["entries"]
    assert entry["message_id"] == reply.id
    assert entry["request"] == "次数で絞って"
    assert entry["uncached_input_tokens"] == 3000
    assert [call["index"] for call in entry["calls"]] == [1, 2]
    assert entry["calls"][1]["cached_input_tokens"] == 1000
    assert all(call["estimated_cost_usd"] is not None for call in entry["calls"])
    assert [tool["name"] for tool in entry["tools"]] == ["visualization_set_filter"]


def test_export_of_all_chats_keeps_to_the_user(db, chat):  # noqa: F811
    _turn(db, chat)
    other = models.User(username="someone-else", hashed_password="unused")
    db.add(other)
    db.commit()
    assert len(usage_export.export(db, chat.user_id)["entries"]) == 1
    assert usage_export.export(db, other.id)["entries"] == []


@pytest.mark.asyncio
async def test_export_endpoint_is_a_json_download(async_client):
    token = await _register(async_client, username="exporter")
    response = await async_client.get("/users/me/usage/export", headers=_bearer(token))
    assert response.status_code == 200
    assert "attachment" in response.headers["content-disposition"]
    assert response.json()["entries"] == []
