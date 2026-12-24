"""Test-only entry point: real HTTP/MCP/DB/SSE, deterministic assistant replies.

Loaded only by docker-compose.test.yml; production never imports this module.
"""

from app.main import app  # noqa: F401
from app.services import llm, turn_service
from app.services.llm import drawing, emitters, events, mcp_client, tuning
from app.services.llm.markup import tool_execution_marker
from app.services.llm.providers.types import UsageData
from app.services.llm.tool_catalog import ToolCatalog
from app.services.llm.tool_executor import ToolExecutor
from common import models


async def scripted_reply(chat_id, user_message, db, **kwargs):
    chat = db.get(models.Chat, chat_id)
    queue = await events.get_event_queue(chat_id)
    catalog = ToolCatalog(await mcp_client.get_tools())
    state = {"network_id": chat.network_id, "executed_calls": []}
    catalog.initialize_turn(state)
    executions = []
    executor = ToolExecutor(db)
    for name, arguments in [
        ("layout_spring", {"network_id": chat.network_id, "k": 0.5, "iterations": 50}),
        ("visualization_generate", {"network_id": chat.network_id}),
    ]:
        # The real executor, so the running tool and a wait for a slot are shown.
        await emitters.emit_tool_event(queue, name, "started", arguments)
        result, status, error = await executor.run(
            name, arguments, chat_id=chat_id, session=None, queue=queue
        )
        await emitters.emit_tool_event(queue, name, status, error)
        if status != "completed":
            raise RuntimeError(error)
        call = {
            "name": name,
            "args": arguments,
            "result": result,
            "status": "completed",
        }
        state["executed_calls"].append(call)
        executions.append(call)
        if name == "visualization_generate":
            await emitters.emit_render_update(queue, await drawing.resolve(result))
    panel = tuning.present_tuning(
        chat_id,
        db,
        {
            "question": "Spring spacing",
            "tools": ["layout_spring", "visualization_generate"],
            "fields": [
                {
                    "tool": "layout_spring",
                    "argument": "k",
                    "kind": "number",
                    "minimum": 0.1,
                    "maximum": 2,
                    "step": 0.1,
                    "suggested": 0.5,
                }
            ],
        },
        state,
    )
    if "error" in panel:
        raise RuntimeError(panel["error"])
    executions.append(
        {
            "name": "offer_parameter_tuning",
            "args": {},
            "result": panel,
            "status": "completed",
        }
    )
    text = "Regression ready. $x^2$\n\n" + tool_execution_marker(2)
    await emitters.emit_message_chunk(queue, text)
    return (
        text,
        [{"step_type": "tool_execution", "tool_calls": executions}],
        UsageData(),
        "lmstudio",
        "e2e-scripted",
    )


llm.process_chat = scripted_reply


async def skip_title(*args, **kwargs):
    return None


turn_service._maybe_autoname_chat = skip_title
