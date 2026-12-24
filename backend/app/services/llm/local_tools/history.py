"""Going back to a display the chat showed earlier (ADR 0028)."""

from pydantic import BaseModel, Field

from .base import LocalTool, LocalToolContext


class RestoreArguments(BaseModel):
    version: int = Field(
        description=(
            "The version number to show again, from `view_list_versions`. "
            "Restoring records a new version; nothing is lost."
        ),
        ge=1,
    )


async def view_list_versions(_args: dict, ctx: LocalToolContext) -> dict:
    from app.services import view_versions

    versions = view_versions.list_versions(ctx.db, ctx.chat_id)
    if not versions:
        return {
            "content": "No display has been recorded in this chat yet.",
            "versions": [],
        }
    current = versions[-1]["number"]
    recent = versions[-15:]
    omitted = len(versions) - len(recent)
    lines = [
        f"v{v['number']}: {v['made_by'] or v['source']} — layout {v['layout']}, "
        f"styles {', '.join(v['styles']) or 'none'}, network {v['network_name']}"
        for v in recent
    ]
    note = f" ({omitted} older versions omitted)" if omitted else ""
    return {
        "content": f"Current display is v{current}{note}.\n" + "\n".join(lines),
        "current": current,
        "versions": recent,
    }


async def view_restore(args: dict, ctx: LocalToolContext) -> dict:
    from app.services import view_versions

    from .. import emitters

    number = int(args["version"])
    try:
        payload, version = await view_versions.restore(ctx.db, ctx.chat_id, number)
    except view_versions.RestoreError as exc:
        return {"error": str(exc)}
    chat_network = view_versions.get(ctx.db, ctx.chat_id, number).network_id
    ctx.turn_state["network_id"] = chat_network
    if ctx.queue is not None and payload:
        await emitters.emit_render_update(ctx.queue, payload)
    new_number = version.number if version else number
    return {
        "content": (
            f"Restored the display of v{number}; it is now shown as v{new_number}. "
            "Styles, layout, coordinates and the computed attributes they show "
            "(groups, centralities) are as they were then."
        ),
        "restored": number,
        "current": new_number,
        "network_id": chat_network,
    }


TOOLS = [
    LocalTool(
        name="view_list_versions",
        description=(
            "List the displays this chat has shown, numbered v1, v2, … with what "
            "produced each (tools, layout, styles, network). Use before "
            "`view_restore` when the user wants an earlier view back "
            "('the colors from before', 'the view before the filter')."
        ),
        handler=view_list_versions,
    ),
    LocalTool(
        name="view_restore",
        description=(
            "Show an earlier display of this chat again, exactly as it was: styles, "
            "layout coordinates and the network that was shown. Prefer this to "
            "re-running tools when the user wants to go back, because a layout or "
            "metric recomputed since has overwritten the old values."
        ),
        handler=view_restore,
        arguments=RestoreArguments,
    ),
]
