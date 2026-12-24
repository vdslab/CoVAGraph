"""SSE event emitters.

Extracted from `CoVAGraphAgent` so that hooks — which have a queue but no agent
instance — emit the exact same event shapes the engine does. The frontend
contract lives here: see `frontend/src/hooks/useChatConnection.js` for the
consumer side of each event name.
"""

import json
from typing import Any, Dict

from .providers.types import UsageData
from .usage import usage_payload


async def emit_message_chunk(queue: Any, text: str) -> None:
    await queue.put({"event": "message_chunk", "data": json.dumps({"content": text})})


async def emit_thinking_chunk(queue: Any, text: str) -> None:
    """Model reasoning, and only that.

    The frontend renders this stream under a "Thinking" heading, so anything
    that is not the model reasoning — a fixed pipeline step, a status line —
    must go through emit_progress instead. See PROGRESS_BLOCK_TAG.
    """
    await queue.put({"event": "thinking_stream", "data": json.dumps({"content": text})})


async def emit_progress(queue: Any, label: str, status: str = "running") -> None:
    """Report a step of work the backend is doing on the user's behalf.

    `status` is "running" or "done"; a new "running" step implicitly completes
    the previous one. This is deliberately not thinking_stream: these labels are
    written by us, not by the model.
    """
    await queue.put(
        {
            "event": "progress",
            "data": json.dumps({"label": label, "status": status}),
        }
    )


async def emit_tool_event(
    queue: Any, tool: str, status: str, args_or_error: Any
) -> None:
    data: Dict[str, Any] = {"tool": tool, "status": status}
    if status == "started":
        data["args"] = args_or_error
    else:
        data["error"] = args_or_error
    await queue.put({"event": "tool_execution", "data": json.dumps(data)})


def wait_reporter(queue: Any):
    """An `execute_tool` `on_wait` that tells the chat a tool waits for its turn.

    Not a `progress` step: those stay listed as done, and a wait should vanish
    once the tool starts (ADR 0091). None when there is no chat to tell.
    """
    if queue is None:
        return None

    async def report(waiting: bool) -> None:
        await queue.put(
            {"event": "tool_wait", "data": json.dumps({"waiting": waiting})}
        )

    return report


async def emit_render_update(queue: Any, vis_data: Dict) -> None:
    await queue.put({"event": "render_update", "data": json.dumps(vis_data)})


async def emit_usage_update(
    queue: Any, usage: UsageData, provider_name: str, model_name: str
) -> None:
    """The running usage total of the turn in progress (not a delta)."""
    await queue.put(
        {
            "event": "usage_update",
            "data": json.dumps(usage_payload(usage, provider_name, model_name)),
        }
    )


async def emit_chat_renamed(queue: Any, chat_id: int, name: str) -> None:
    await queue.put(
        {
            "event": "chat_renamed",
            "data": json.dumps({"chat_id": chat_id, "name": name}),
        }
    )


async def emit_stored_message(queue: Any, message: Any) -> None:
    """A stored `models.ChatMessage` as a whole reply. Terminal on the frontend.

    Sent with role "assistant" whatever the stored role, as the panel expects.
    """
    created_at = message.created_at.isoformat() if message.created_at else None
    await queue.put(
        {
            "event": "message",
            "data": json.dumps(
                {
                    "id": message.id,
                    "role": "assistant",
                    "content": message.content,
                    "created_at": created_at,
                }
            ),
        }
    )


async def emit_message_complete(queue: Any, payload: Dict[str, Any]) -> None:
    """The end of a streamed turn. Terminal on the frontend."""
    await queue.put({"event": "message_complete", "data": json.dumps(payload)})


async def emit_agent_error(queue: Any, error: BaseException) -> None:
    await queue.put({"event": "agent_error", "data": json.dumps(str(error))})
