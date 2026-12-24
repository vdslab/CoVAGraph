"""CPU tools preserve their schemas and do not block concurrent MCP requests."""

import threading

import anyio
from mcp import Client

from app.core.mcp import RUNNING, TOOL_THREADS, WAITING, GraphMCPServer


def test_sync_tool_runs_in_a_worker_thread_and_keeps_its_schema():
    server = GraphMCPServer("test")
    seen = {}

    @server.tool()
    def busy(n: int) -> int:
        """Double n."""
        seen["thread"] = threading.current_thread()
        return n * 2

    async def check():
        tools = await server.list_tools()
        assert tools[0].input_schema["properties"]["n"]["type"] == "integer"
        result = await server.call_tool("busy", {"n": 21})
        assert not result.is_error
        assert "42" in result.content[0].text

    anyio.run(check)
    assert seen["thread"] is not threading.main_thread()
    assert busy(2) == 4  # Internal callers retain the synchronous entry point.


def test_slow_tool_keeps_the_event_loop_available():
    server = GraphMCPServer("test")
    entered, release = threading.Event(), threading.Event()

    @server.tool()
    def slow() -> str:
        entered.set()
        assert release.wait(5)
        return "done"

    async def check():
        async with anyio.create_task_group() as group:
            group.start_soon(server.call_tool, "slow", {})
            with anyio.fail_after(3):
                while not entered.is_set():
                    await anyio.sleep(0.01)
                assert await server.list_tools()
            release.set()

    anyio.run(check)


def test_only_a_call_that_waits_for_a_slot_reports_it():
    server = GraphMCPServer("test")
    release = threading.Event()

    @server.tool()
    def slow() -> str:
        assert release.wait(5)
        return "done"

    @server.tool()
    def quick() -> str:
        return "done"

    messages = {"slow": [], "quick": []}

    async def call(client, name):
        async def on_progress(progress, total, message):
            messages[name].append(message)

        result = await client.call_tool(name, {}, progress_callback=on_progress)
        assert not result.is_error

    async def check():
        async with Client(server) as client, anyio.create_task_group() as group:
            for _ in range(int(TOOL_THREADS.total_tokens)):
                group.start_soon(call, client, "slow")
            with anyio.fail_after(5):
                while TOOL_THREADS.available_tokens:
                    await anyio.sleep(0.01)
                group.start_soon(call, client, "quick")
                while messages["quick"] != [WAITING]:
                    await anyio.sleep(0.01)
            release.set()

    anyio.run(check)
    assert messages == {"slow": [], "quick": [WAITING, RUNNING]}
    assert TOOL_THREADS.available_tokens == TOOL_THREADS.total_tokens
