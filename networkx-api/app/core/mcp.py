"""MCP registration with bounded CPU work and synchronous internal entry points."""

import contextvars
import functools
import inspect

import anyio
from mcp.server import MCPServer
from mcp.types import ToolAnnotations

TOOL_THREADS = anyio.CapacityLimiter(4)

# Progress messages of a call that found every slot taken. The backend matches
# them (`mcp_client.py`) to tell the user they are waiting; change both (ADR 0091).
WAITING = "waiting"
RUNNING = "running"

# The MCP request being answered; None for a call made without one (tests).
_request = contextvars.ContextVar("mcp_request", default=None)

# For a tool that changes nothing a user could see: no stored attribute,
# style, layout or network. Filling in a cached `measurement` or `description`
# on first read (`logic/attributes/stats.py`) does not count; that value is
# the same whether or not it was saved.
READ_ONLY = ToolAnnotations(read_only_hint=True)


class GraphMCPServer(MCPServer):
    """Register sync tools through the public API with a shared worker limit.

    Keep the decorated Python function synchronous for internal callers. Only
    the MCP entry point is async; long layouts cannot block the server or start
    an unbounded number of simultaneous graph calculations. A call that has to
    wait for a slot reports when it starts waiting and when it starts running.
    """

    async def call_tool(self, name, arguments, context=None):
        token = _request.set(context)
        try:
            return await super().call_tool(name, arguments, context)
        finally:
            _request.reset(token)

    def tool(self, *args, **kwargs):
        register = super().tool(*args, **kwargs)

        def decorate(fn):
            if inspect.iscoroutinefunction(fn):
                return register(fn)

            @functools.wraps(fn)
            async def run_in_thread(*call_args, **call_kwargs):
                request = _request.get()
                waits = request is not None and TOOL_THREADS.available_tokens < 1
                if waits:
                    await request.report_progress(0, 1, WAITING)
                async with TOOL_THREADS:
                    if waits:
                        await request.report_progress(1, 1, RUNNING)
                    return await anyio.to_thread.run_sync(
                        functools.partial(fn, *call_args, **call_kwargs)
                    )

            register(run_in_thread)
            return fn

        return decorate


mcp = GraphMCPServer("NetworkX Agent")
