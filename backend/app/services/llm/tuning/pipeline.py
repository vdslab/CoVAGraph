"""Re-running a panel's pipeline with changed parameters, from words or the panel.

The agent (`apply_parameter_tuning`) and the panel (`POST .../apply`) both go
through `apply()`, so they share one state. See ADR 0016.
"""

import asyncio
import copy
import json
from datetime import datetime, timezone
from typing import Any, Literal

from pydantic import ValidationError

from app.core.database import for_update
from app.core.timeutil import as_utc
from common import models

from .. import drawing, emitters, mcp_client
from .forms import (
    ApplyRequest,
    TuningError,
    TuningExecutionError,
    TuningInactive,
    coerce_value,
    format_value,
    readable_error,
)
from .panel import active_tuning
from .scope import OFFER_TOOL

# One pipeline run per panel at a time. An asyncio lock, not a row lock: a row
# lock cannot be held across the tool awaits (ADR 0038). One worker process.
_apply_locks: dict[str, asyncio.Lock] = {}


def _drawn_counts(result):
    """(nodes, edges) a result says were drawn, or None for a non-drawing result."""
    if drawing.is_receipt(result):
        return result.get("node_count"), result.get("link_count")
    if drawing.is_drawing(result):
        return len(result["nodes"]), len(result["links"])
    return None


def _summarize(result) -> str:
    counts = _drawn_counts(result)
    if counts is not None:
        text = f"rendered {counts[0]} nodes, {counts[1]} edges"
        # The number of categories is what a granularity change is judged by.
        color = (result.get("legend") or {}).get("node_color") or {}
        if color.get("type") == "categorical" and isinstance(
            color.get("mapping"), dict
        ):
            text += f"; {color.get('attribute')}: {len(color['mapping'])} categories"
        return text
    if isinstance(result, dict):
        for key in ("message", "content", "result"):
            if isinstance(result.get(key), str):
                return result[key][:300]
        return json.dumps(result, ensure_ascii=False, default=str)[:300]
    return str(result)[:300]


async def apply(
    db,
    row,
    changes: dict[str, Any],
    *,
    source: Literal["agent", "form"],
    active_network_id: int,
    via: str | None = None,
    schemas: dict[str, dict] | None = None,
    session=None,
    queue=None,
) -> dict:
    """Re-run the pipeline with `changes` ({"tool.argument": value}) and draw it.

    Only the agent may change arguments that are not panel fields. Nothing is
    persisted unless every step succeeds.

    Commits `db` before running the pipeline and again after recording it: the
    panel row is locked only around those two short transactions, never while a
    tool is awaited (ADR 0038).
    """
    tuning_id = row.id
    lock = _apply_locks.setdefault(tuning_id, asyncio.Lock())
    async with lock:
        try:
            row = _lock_active(db, tuning_id, active_network_id)
            plan = _plan(row, changes, source=source, schemas=schemas)
        except Exception:
            db.rollback()
            raise
        network_id = row.network_id
        db.commit()  # releases the row lock before the first tool call
        if not plan["changes"]:
            return {**plan, "steps": [], "visualization": None}

        results, visualization = await _run_pipeline(
            plan["steps"], network_id, session, emitters.wait_reporter(queue)
        )

        try:
            row = _lock_active(db, tuning_id, active_network_id)
            _record(db, row, plan, results, visualization, source, via)
        except Exception:
            db.rollback()
            raise
        db.commit()

    if visualization is not None and queue is not None:
        await emitters.emit_render_update(queue, visualization)
    return {
        "changes": plan["changes"],
        "values": plan["values"],
        "steps": results,
        "visualization": visualization,
    }


def _lock_active(db, tuning_id, active_network_id):
    row = (
        for_update(db, db.query(models.ParameterTuning).filter_by(id=tuning_id))
        .populate_existing()
        .one()
    )
    if row.status != "active" or row.network_id != active_network_id:
        raise TuningInactive("These adjustable fields are no longer active")
    return row


def _plan(row, changes, *, source, schemas) -> dict:
    """The new steps and values for `changes`; touches neither the row nor the db."""
    if not changes:
        raise TuningError("No changes given")

    fields = {spec["id"]: spec for spec in row.specification["fields"]}
    steps = copy.deepcopy(row.steps)
    by_tool = {step["tool"]: step for step in steps}
    values = dict(row.values)
    diff = []
    for param, value in changes.items():
        tool, _, argument = param.partition(".")
        if param in fields:
            value = coerce_value(fields[param], value)
            before = values.get(param)
            values[param] = value
        else:
            if source != "agent":
                raise TuningError(f"'{param}' is not one of the adjustable fields")
            if tool not in by_tool:
                raise TuningError(
                    f"'{tool}' is not part of this pipeline ({', '.join(by_tool)})"
                )
            # These calls skip the ownership guard, so what they act on is fixed.
            if argument.endswith(("network_id", "subgraph_id")):
                raise TuningError(f"{argument} cannot be tuned")
            if schemas is not None and argument not in schemas.get(tool, {}):
                raise TuningError(f"'{tool}' has no argument '{argument}'")
            before = by_tool[tool]["arguments"].get(argument)
        if value is None:
            by_tool[tool]["arguments"].pop(argument, None)
        else:
            by_tool[tool]["arguments"][argument] = value
        if before != value:
            diff.append({"param": param, "before": before, "after": value})
    return {"changes": diff, "values": values, "steps": steps}


async def _run_pipeline(steps, network_id, session, on_wait=None):
    """Run every step; no db access, so no transaction is open while it awaits."""
    results, last = [], None
    for step in steps:
        try:
            result = await mcp_client.execute_tool(
                step["tool"], step["arguments"], session=session, on_wait=on_wait
            )
        except Exception as exc:
            raise TuningExecutionError(step["tool"], str(exc)) from exc
        if isinstance(result, dict) and result.get("error"):
            raise TuningExecutionError(step["tool"], str(result["error"]))
        results.append({"tool": step["tool"], "message": _summarize(result)})
        last = result

    # The rows come over REST, never in a tool result (ADR 0045). A pipeline
    # that did not end in a drawing tool is drawn from the saved style.
    try:
        visualization = await drawing.resolve(last)
        if visualization is None:
            visualization = await drawing.fetch(network_id)
    except Exception as exc:
        raise TuningExecutionError("visualization", str(exc)) from exc
    return results, visualization if drawing.is_drawing(visualization) else None


def _record(db, row, plan, results, visualization, source, via=None) -> None:
    now = datetime.now(timezone.utc)
    if visualization is not None:
        chat = db.get(models.Chat, row.chat_id)
        if chat is not None:
            chat.visualization_state = visualization

    entry = {
        "changes": plan["changes"],
        "source": source,
        "summary": results[-1]["message"] if results else "",
        "at": now.isoformat(),
    }
    if via is not None:
        entry["via"] = via  # "webmcp": applied by a development agent (ADR 0076)
    history = list(row.history or [])
    history.append(entry)
    row.history = history
    row.steps = plan["steps"]
    row.values = plan["values"]
    row.last_result = results
    row.last_applied_at = now
    if source == "agent":
        # The agent made (and reports) this change itself.
        row.reported_at = now


def rewind(db, chat_id, network_id, moment, note: str = "") -> list[dict]:
    """Set the active panel back to the values it had at `moment` (ADR 0095).

    Called when an earlier display is restored: the canvas goes back without
    running the pipeline, so the values must follow or the next "a bit finer"
    starts from a value the canvas no longer shows. Changes made after
    `moment` are undone, newest first, and recorded as one more change, so
    going back is itself undone the same way. Returns the changes; the caller
    commits.
    """
    row = active_tuning(db, chat_id, network_id)
    if row is None:
        return []
    row = (
        for_update(db, db.query(models.ParameterTuning).filter_by(id=row.id))
        .populate_existing()
        .one()
    )
    earlier = {}
    for entry in reversed(row.history or []):
        if as_utc(entry["at"]) <= as_utc(moment):
            break
        for change in entry["changes"]:
            earlier[change["param"]] = change["before"]

    steps = copy.deepcopy(row.steps)
    by_tool = {step["tool"]: step for step in steps}
    values = dict(row.values)
    changes = []
    for param, value in earlier.items():
        tool, _, argument = param.partition(".")
        arguments = by_tool[tool]["arguments"]
        before = values.get(param) if param in values else arguments.get(argument)
        if value is None:
            arguments.pop(argument, None)
        else:
            arguments[argument] = value
        if param in values:
            values[param] = value
        if before != value:
            changes.append({"param": param, "before": before, "after": value})
    if changes:
        row.steps = steps
        row.values = values
        row.last_result = None  # it describes the display just left
        row.history = [
            *(row.history or []),
            {
                "changes": changes,
                "source": "restore",
                "summary": note,
                "at": datetime.now(timezone.utc).isoformat(),
            },
        ]
    return changes


async def apply_from_agent(
    chat_id, db, arguments, turn_state, queue=None, session=None
):
    """`apply_parameter_tuning`: the words path onto the shared state."""
    try:
        request = ApplyRequest.model_validate(arguments)
    except ValidationError as error:
        return {"error": readable_error(error)}
    chat = db.query(models.Chat).filter_by(id=chat_id).one()
    query = db.query(models.ParameterTuning).filter_by(chat_id=chat_id, status="active")
    if request.tuning_id:
        row = query.filter_by(id=request.tuning_id).first()
    else:
        row = active_tuning(db, chat_id, chat.network_id)
    if row is None and request.tuning_id:
        closed = (
            db.query(models.ParameterTuning)
            .filter_by(id=request.tuning_id, chat_id=chat_id, status="confirmed")
            .first()
        )
        if closed is not None:
            values = ", ".join(
                f"{param} = {format_value(value)}"
                for param, value in closed.values.items()
            )
            return {
                "error": f"The user already confirmed these fields with {values}; "
                "the canvas shows these values. Nothing to apply: do not re-run "
                "the tools for the same values."
            }
    if row is None:
        return {
            "error": "No active adjustable fields for this view. Re-run the tool "
            "directly with the new value instead (and "
            f"{OFFER_TOOL} afterwards if useful)."
        }

    catalog = turn_state.get("tool_catalog")
    schemas = None
    if catalog is not None:
        schemas = {}
        for step in row.steps:
            definition = catalog.get(step["tool"])
            schemas[step["tool"]] = (
                ((definition.parameters or {}).get("properties") or {})
                if definition
                else {}
            )

    try:
        outcome = await apply(
            db,
            row,
            {change.param: change.value for change in request.changes},
            source="agent",
            active_network_id=chat.network_id,
            schemas=schemas,
            session=session,
            queue=queue,
        )
    except (TuningError, TuningExecutionError) as error:
        db.rollback()
        return {"error": str(error)}
    return {
        "tuning_id": row.id,
        "changes": outcome["changes"],
        "values": outcome["values"],
        "steps": outcome["steps"],
    }
