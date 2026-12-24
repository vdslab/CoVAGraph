import asyncio
import json
import os
import time
from collections.abc import Awaitable, Callable
from contextlib import AsyncExitStack, asynccontextmanager

import anyio
import httpx2
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client
from mcp.shared.exceptions import MCPError
from mcp.types import CONNECTION_CLOSED, INVALID_REQUEST

from app.core.logging import get_logger
from app.core.networkx_api import NETWORKX_API_URL

from .providers.types import ToolDefinition
from .tool_schema import provider_safe_schema

logger = get_logger(__name__)

MCP_ENDPOINT = f"{NETWORKX_API_URL.rstrip('/')}/mcp/"


# Discovered tool definitions, cached to avoid a list_tools() round trip per turn.
_tools_cache = None
_tools_cache_at = 0.0

# Seconds before the cache is re-fetched. Without an expiry this was a
# process-lifetime cache with no invalidation, so adding or renaming a tool on
# networkx-api required restarting the backend to see it — painful during
# development and a silent source of "tool not found" in production after a
# one-sided deploy. 0 disables expiry.
TOOLS_CACHE_TTL_SECONDS = float(os.getenv("MCP_TOOLS_CACHE_TTL") or 300)

# Seconds to open an MCP session (connect and `initialize`). Short: a healthy
# server answers in well under a second.
CONNECT_TIMEOUT_SECONDS = float(os.getenv("MCP_CONNECT_TIMEOUT") or 15)

# Seconds a whole tool call may take, session setup included. Without a bound, a
# session that stalled after `initialize` left the upload spinner turning
# forever with nothing in any log. It must stay above the slowest legitimate
# call (a large layout requested from chat), so it is generous.
CALL_TIMEOUT_SECONDS = float(os.getenv("MCP_CALL_TIMEOUT") or 600)

# Progress messages networkx-api sends when a call has to wait for a free slot
# and when it then starts (`networkx-api/app/core/mcp.py`, ADR 0091).
_WAIT_MESSAGES = {"waiting": True, "running": False}

# Told True when the call starts waiting for a slot and False when it runs.
OnWait = Callable[[bool], Awaitable[None]]


class ToolTimeoutError(RuntimeError):
    """A tool call that did not finish within CALL_TIMEOUT_SECONDS."""

    def __init__(self, tool_name: str, seconds: float):
        super().__init__(
            f"Tool '{tool_name}' did not respond within {seconds:g} seconds. "
            "The connection to the analysis server may have stalled; try again."
        )
        self.tool_name = tool_name
        self.seconds = seconds


def invalidate_tools_cache() -> None:
    """Force the next get_tools() to re-discover from the MCP server."""
    global _tools_cache, _tools_cache_at
    _tools_cache = None
    _tools_cache_at = 0.0
    logger.info("MCP tool cache invalidated")


def _tools_cache_is_fresh() -> bool:
    if _tools_cache is None:
        return False
    if TOOLS_CACHE_TTL_SECONDS <= 0:
        return True
    return (time.monotonic() - _tools_cache_at) < TOOLS_CACHE_TTL_SECONDS


def _truncate_args_for_log(arguments: dict) -> dict:
    """Truncate large string values (e.g. whole GraphML documents) before logging."""
    log_args = arguments.copy()
    for k, v in log_args.items():
        if isinstance(v, str) and len(v) > 100:
            log_args[k] = v[:100] + f"... ({len(v)} chars)"
    return log_args


# MCP protocol operations offered to the model as tools; `_execute_internal`
# answers them itself instead of calling the server's tool of that name.
_PROTOCOL_TOOLS = (
    ToolDefinition(
        name="read_resource",
        description="Reads a resource from the MCP server using its URI.",
        parameters={
            "type": "object",
            "properties": {
                "uri": {
                    "type": "string",
                    "description": (
                        "The URI of the resource to read "
                        "(e.g., network://1/attributes/nodes)"
                    ),
                }
            },
            "required": ["uri"],
        },
    ),
    ToolDefinition(
        name="list_resources",
        description=(
            "Lists the MCP server's resources. Every network resource is a URI "
            "template (e.g. network://{network_id}/metadata): fill in the "
            "placeholders, then call read_resource with the result."
        ),
        parameters={
            "type": "object",
            "properties": {},
        },
    ),
)


async def get_tools() -> list[ToolDefinition]:
    """Discover the NetworkXAPI MCP server's tools.

    Returns:
        The tools as provider-agnostic `ToolDefinition` objects, served from a
        cache while it is fresh.
    """
    global _tools_cache, _tools_cache_at
    if _tools_cache_is_fresh():
        return _tools_cache

    async with session_scope() as session:
        result = await session.list_tools()

    tool_list = [_mcp_to_tool_definition(tool) for tool in result.tools]
    tool_list.extend(_PROTOCOL_TOOLS)
    _tools_cache = tool_list
    _tools_cache_at = time.monotonic()
    logger.info(f"Discovered {len(tool_list)} MCP tools")
    return tool_list


def _mcp_to_tool_definition(mcp_tool) -> ToolDefinition:
    """Converts an MCP Tool definition to a provider-agnostic ToolDefinition."""
    tool_name = str(getattr(mcp_tool, "name", None) or mcp_tool.get("name"))
    tool_desc = str(
        getattr(mcp_tool, "description", None) or mcp_tool.get("description")
    )
    tool_schema = getattr(mcp_tool, "input_schema", None) or mcp_tool.get(
        "input_schema"
    )

    return ToolDefinition(
        name=tool_name,
        description=tool_desc,
        parameters=provider_safe_schema(tool_schema),
    )


@asynccontextmanager
async def session_scope():
    """Context manager that yields a connected ClientSession.

    Example:
        async with session_scope() as session:
             await session.call_tool(...)
    """
    timeout = httpx2.Timeout(CALL_TIMEOUT_SECONDS, connect=CONNECT_TIMEOUT_SECONDS)
    try:
        async with httpx2.AsyncClient(timeout=timeout) as client:
            async with streamable_http_client(MCP_ENDPOINT, http_client=client) as (
                read,
                write,
            ):
                async with ClientSession(read, write) as session:
                    async with asyncio.timeout(CONNECT_TIMEOUT_SECONDS):
                        await session.initialize()
                    yield session
    except Exception as e:  # Logged and re-raised, unwrapped from its task group.
        _log_exception_details(e, "MCP Session connection")
        raise _unwrap_exception(e) from e


class ToolConnectionLost(RuntimeError):
    """The connection to networkx-api dropped while a tool was running."""

    def __init__(self, tool_name: str):
        super().__init__(
            f"The connection to the graph service dropped while {tool_name} was "
            "running (the service restarted or was overloaded), so it returned no "
            "result. The connection has been re-opened: calling the tool again "
            "is safe."
        )


class ToolResultTooLarge(RuntimeError):
    """A tool's result exceeded what one MCP message may carry.

    The transport reports this as a closed connection, but the tool ran and
    would return the same oversized result again, so it must not be retried
    as it was (ADR 0045).
    """

    def __init__(self, tool_name: str):
        super().__init__(
            f"{tool_name} ran, but its result was too large to return. Calling "
            "it again the same way will fail the same way. Ask for less: lower "
            "`limit`, narrow the selection, or use a tool that returns a summary."
        )


def _is_oversized_result(e: BaseException) -> bool:
    """The client cut the stream because one event passed its size limit."""
    return isinstance(e, MCPError) and "byte limit" in str(e)


def _is_connection_error(e: BaseException) -> bool:
    if isinstance(
        e,
        (
            anyio.ClosedResourceError,
            anyio.BrokenResourceError,
            anyio.EndOfStream,
            ConnectionError,
        ),
    ):
        return True
    return isinstance(e, MCPError) and e.error.code == CONNECTION_CLOSED


class ResilientSession:
    """A turn-long MCP session that re-opens itself after the connection drops.

    A dropped SSE stream (networkx-api restarting, or a stalled event loop)
    used to leave the turn holding a dead session: every later call failed in
    a millisecond with an empty message (chat 277). Now the next call opens a
    fresh connection. A call that never reached the server is retried once; a
    call cut off mid-run is reported as `ToolConnectionLost`, never re-run
    blindly, since it may have been minutes of work.
    """

    def __init__(self):
        self._stack: AsyncExitStack | None = None
        self.session: ClientSession | None = None

    async def __aenter__(self):
        await self._connect()
        return self

    async def __aexit__(self, *exc_info):
        await self._close()
        return False

    async def _connect(self):
        stack = AsyncExitStack()
        try:
            self.session = await stack.enter_async_context(session_scope())
        except BaseException:
            await stack.aclose()
            raise
        self._stack = stack

    async def _close(self):
        stack, self._stack, self.session = self._stack, None, None
        if stack is None:
            return
        try:
            await stack.aclose()
        except Exception as e:  # A broken stream often fails on the way out too.
            logger.warning(f"Closing a dropped MCP session raised: {e!r}")

    async def run(self, label: str, operation):
        """`await operation(session)`, reconnecting around a dropped connection."""
        if self.session is None:
            await self._connect()
        try:
            return await operation(self.session)
        except Exception as e:
            # The Streamable HTTP manager rejects expired session IDs before
            # dispatch. A general INVALID_REQUEST or a mid-call loss is different.
            rejected = (
                isinstance(e, MCPError)
                and e.error.code == INVALID_REQUEST
                and e.error.message == "Session not found"
            )
            if not rejected and not _is_connection_error(e):
                raise
            # The write side was already closed: the request never left.
            never_sent = isinstance(e, anyio.ClosedResourceError)
            logger.warning(f"MCP connection lost during {label} ({e!r}); reconnecting")
            await self._close()
            await self._connect()
            if _is_oversized_result(e):
                raise ToolResultTooLarge(label) from e
            if never_sent or rejected:
                return await operation(self.session)
            raise ToolConnectionLost(label) from e


def _unwrap_exception(e: BaseException) -> BaseException:
    """The single exception inside a (nested) one-member exception group."""
    if isinstance(e, BaseExceptionGroup) and len(e.exceptions) == 1:
        return _unwrap_exception(e.exceptions[0])
    return e


async def execute_tool(
    tool_name: str,
    arguments: dict,
    session: ClientSession = None,
    on_wait: OnWait | None = None,
):
    """Run a tool on networkx-api's MCP server and return its parsed result.

    Uses `session` when given (a `ResilientSession` reconnects around a
    dropped connection); otherwise opens a session for this one call. `on_wait`
    is called only if the server is too busy to start the tool at once.
    """
    logger.info(
        f"Executing tool: {tool_name} with arguments: "
        f"{_truncate_args_for_log(arguments)}"
    )

    try:
        async with asyncio.timeout(CALL_TIMEOUT_SECONDS):
            if isinstance(session, ResilientSession):
                return await session.run(
                    tool_name,
                    lambda live: _execute_internal(live, tool_name, arguments, on_wait),
                )
            if session:
                return await _execute_internal(session, tool_name, arguments, on_wait)
            async with session_scope() as new_session:
                return await _execute_internal(
                    new_session, tool_name, arguments, on_wait
                )
    except TimeoutError as e:
        logger.error(
            f"Tool {tool_name} timed out after {CALL_TIMEOUT_SECONDS:g}s "
            f"(args {_truncate_args_for_log(arguments)})"
        )
        raise ToolTimeoutError(tool_name, CALL_TIMEOUT_SECONDS) from e


def _parse_json_text(text: str) -> dict:
    """A JSON body as a dict: a list is wrapped as `{"result": [...]}`.

    Raises json.JSONDecodeError for text that is not JSON.
    """
    parsed = json.loads(text)
    if isinstance(parsed, list):
        return {"result": parsed}
    return parsed


async def _read_resource_as_tool(session: ClientSession, uri: str) -> dict:
    """The `read_resource` protocol tool: a resource's first content item."""
    result = await session.read_resource(uri)
    content_item = result.contents[0]
    mime = getattr(content_item, "mime_type", None) or "text/plain"
    if "application/json" in mime:
        try:
            return _parse_json_text(content_item.text)
        except json.JSONDecodeError:
            return {"content": content_item.text, "error": "Invalid JSON"}
    return {"content": content_item.text}


async def _list_resources_as_tool(session: ClientSession) -> dict:
    """The `list_resources` protocol tool: fixed resources and URI templates.

    MCP lists a resource with a placeholder (`network://{network_id}/...`)
    only under `resources/templates/list`, and every resource this server
    has is one, so `resources/list` alone would answer with nothing.
    """
    result = await session.list_resources()
    templates = await session.list_resource_templates()
    return {
        "resources": [
            {
                "uri": r.uri,
                "name": r.name,
                "description": r.description,
                "mimeType": r.mime_type,
            }
            for r in result.resources
        ],
        "resource_templates": [
            {
                "uriTemplate": t.uri_template,
                "name": t.name,
                "description": t.description,
                "mimeType": t.mime_type,
            }
            for t in templates.resource_templates
        ],
    }


async def _call_server_tool(
    session: ClientSession,
    tool_name: str,
    arguments: dict,
    on_wait: OnWait | None = None,
) -> dict:
    options = {}
    if on_wait is not None:

        async def on_progress(progress, total, message):
            if message in _WAIT_MESSAGES:
                await on_wait(_WAIT_MESSAGES[message])

        options["progress_callback"] = on_progress
    result = await session.call_tool(tool_name, arguments, **options)
    # Tools answer in text content, normally one JSON document.
    output_text = "".join(
        content.text for content in result.content if content.type == "text"
    )
    if result.is_error:
        raise RuntimeError(f"Tool execution failed: {output_text}")
    try:
        return _parse_json_text(output_text)
    except json.JSONDecodeError:
        return {"content": output_text}


async def _execute_internal(
    session: ClientSession,
    tool_name: str,
    arguments: dict,
    on_wait: OnWait | None = None,
):
    try:
        if tool_name == "read_resource":
            return await _read_resource_as_tool(session, arguments.get("uri"))
        if tool_name == "list_resources":
            return await _list_resources_as_tool(session)
        return await _call_server_tool(session, tool_name, arguments, on_wait)
    except Exception as e:  # Logged and re-raised, unwrapped from its task group.
        _log_exception_details(
            e,
            f"executing tool {tool_name} with args {_truncate_args_for_log(arguments)}",
        )
        raise _unwrap_exception(e) from e


async def get_resource(uri: str, session: ClientSession = None) -> dict | list:
    """Directly reads a resource from the MCP server.

    Useful for internal context validation.
    """
    try:
        if isinstance(session, ResilientSession):
            return await session.run(
                uri, lambda live: _read_resource_internal(live, uri)
            )
        if session:
            return await _read_resource_internal(session, uri)

        async with session_scope() as session:
            return await _read_resource_internal(session, uri)
    except Exception as e:
        # Callers read {} as "could not be read" (`context._failed`), which is
        # how an unreadable resource is told apart from an empty one.
        _log_exception_details(e, f"reading resource {uri}")
        return {}


async def _read_resource_internal(session: ClientSession, uri: str) -> dict | list:
    result = await session.read_resource(uri)
    content_item = result.contents[0]

    text = getattr(content_item, "text", None)
    if not text:
        return {}

    # Parse by content, not by declared mime type. FastMCP labels a resource
    # text/plain unless the server passes mime_type explicitly, and trusting the
    # label meant a JSON body was silently discarded — the network context and
    # the post-upload overview then reported "no attributes" for every graph.
    try:
        return json.loads(text)
    except ValueError:
        mime = getattr(content_item, "mime_type", None) or "text/plain"
        logger.warning(
            f"Resource {uri} returned unparseable content (mime_type={mime}); "
            "expected a JSON object"
        )
        return {}


def _log_exception_details(e: BaseException, context: str) -> None:
    """Log `e`, listing each member of an exception group on its own line."""
    if not isinstance(e, BaseExceptionGroup):
        logger.error(f"Error in {context}: {e}")
        return
    logger.error(f"TaskGroup/ExceptionGroup error in {context}: {e}")
    for i, sub_exc in enumerate(e.exceptions):
        logger.error(f"  Sub-exception {i + 1}: {type(sub_exc).__name__}: {sub_exc}")
        if "connection" in str(sub_exc).lower():
            logger.error(f"  -> Likely connection issue in {context}")
