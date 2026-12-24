"""A tool queued behind other calculations is announced to the chat (ADR 0091)."""

import asyncio
import json
from types import SimpleNamespace

import pytest

from app.services.llm import emitters, mcp_client


class FakeSession:
    """Answers one call after sending the given progress messages."""

    def __init__(self, *messages):
        self.messages = messages

    async def call_tool(self, name, arguments, progress_callback=None):
        for message in self.messages:
            await progress_callback(0, 1, message)
        content = SimpleNamespace(type="text", text='{"ok": true}')
        return SimpleNamespace(content=[content], is_error=False)


@pytest.mark.asyncio
async def test_a_wait_reaches_the_chat_as_tool_wait_events():
    queue = asyncio.Queue()
    result = await mcp_client.execute_tool(
        "layout_spring",
        {},
        session=FakeSession("waiting", "something else", "running"),
        on_wait=emitters.wait_reporter(queue),
    )
    assert result == {"ok": True}
    events = [queue.get_nowait() for _ in range(queue.qsize())]
    assert [e["event"] for e in events] == ["tool_wait", "tool_wait"]
    assert [json.loads(e["data"]) for e in events] == [
        {"waiting": True},
        {"waiting": False},
    ]


@pytest.mark.asyncio
async def test_without_a_chat_nothing_is_reported():
    assert emitters.wait_reporter(None) is None
    assert await mcp_client.execute_tool("t", {}, session=FakeSession()) == {"ok": True}
