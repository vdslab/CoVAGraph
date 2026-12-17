"""Creating, serializing and confirming a tuning panel."""

import copy
from datetime import datetime, timezone
from uuid import uuid4

from pydantic import ValidationError

from app.core.database import for_update
from common import models

from .attributes import attribute_options
from .forms import (
    TuningError,
    TuningForm,
    coerce_value,
    format_bounds,
    format_value,
    non_english,
    readable_error,
    schema_types,
    schema_value,
    tool_properties,
)
from .scope import APPLY_TOOL, MAX_HISTORY, OFFER_TOOL, is_tunable_tool

# --- lifecycle --------------------------------------------------------------


def _earlier_calls(db, chat_id, tools) -> list[dict]:
    """Successful calls of `tools` from earlier turns of this chat, oldest first.

    A user often asks to tune a result in the turn after it was drawn ("make
    the granularity adjustable"), so the pipeline cannot be limited to this
    turn. Stored arguments are the model's; `network_id` is filled in by
    `_build` exactly as the normalizer would have.
    """
    rows = (
        db.query(models.ToolExecution)
        .join(
            models.ChatMessage, models.ToolExecution.message_id == models.ChatMessage.id
        )
        .filter(
            models.ChatMessage.chat_id == chat_id,
            models.ToolExecution.tool_name.in_(list(tools)),
            models.ToolExecution.status == "completed",
        )
        .order_by(models.ToolExecution.id)
        .all()
    )
    return [
        {"name": row.tool_name, "args": row.arguments or {}, "status": "completed"}
        for row in rows
    ]


def _build(form: TuningForm, turn_state: dict, network_id: int, earlier=(), db=None):
    # This turn's calls come last, so they win over earlier turns.
    executed = list(earlier) + list(turn_state.get("executed_calls") or [])
    catalog = turn_state.get("tool_catalog")

    steps = []
    for tool in form.tools:
        if not is_tunable_tool(tool):
            raise TuningError(
                f"'{tool}' cannot be re-run with adjusted values: only analysis_*, "
                "layout_* and visualization_* tools that keep the current view can."
            )
        runs = [
            c
            for c in executed
            if c["name"] == tool
            and c["status"] == "completed"
            and (c.get("args") or {}).get("network_id", network_id) == network_id
        ]
        if not runs:
            raise TuningError(
                f"'{tool}' has not run successfully on the current view. Run the "
                f"pipeline first, then call {OFFER_TOOL} for it."
            )
        arguments = copy.deepcopy(runs[-1].get("args") or {})
        arguments["network_id"] = network_id
        steps.append({"tool": tool, "arguments": arguments})
    base = {step["tool"]: step["arguments"] for step in steps}

    specs, values, suggested = [], {}, {}
    for field in form.fields:
        properties = tool_properties(catalog, field.tool)
        prop = properties.get(field.argument)
        if prop is None:
            raise TuningError(
                f"'{field.tool}' has no argument '{field.argument}'. "
                f"Available: {', '.join(sorted(properties))}"
            )
        types = schema_types(prop)
        integer = "integer" in types and "number" not in types
        spec = field.model_dump()
        tool_description = prop.get("description") or ""
        if not field.explanation and non_english(form, field):
            raise TuningError(
                f"{field.id}: write `explanation` in the conversation language; the "
                "tool's own description is English and would reach the user as is."
            )
        spec.update(
            id=field.id,
            description=field.explanation or tool_description,
            tool_description=tool_description,
            integer=integer,
        )
        if field.kind == "attribute":
            if "string" not in types:
                raise TuningError(
                    f"{field.id} does not name an attribute; kind='attribute' is for "
                    "arguments such as `attribute` that take an attribute name."
                )
            current_name = base[field.tool].get(field.argument)
            options = attribute_options(
                db, network_id, field.entity, field.accepts, keep=current_name
            )
            if len(options) < 2:
                raise TuningError(
                    f"{field.id}: the network has fewer than two "
                    f"{field.accepts} {field.entity} attributes to choose from."
                )
            # Drawn as a select; `source` lets the panel say where the list came from.
            spec.update(kind="select", options=options, source="attribute")
        elif field.kind == "select":
            enum = schema_value(prop, "enum")
            if enum and not set(field.options) <= set(enum):
                raise TuningError(f"{field.id}: options must be among {enum}")
        else:
            if not types & {"number", "integer"}:
                raise TuningError(
                    f"{field.id} is not numeric; use kind='select' with its options."
                )
            low, high = schema_value(prop, "minimum"), schema_value(prop, "maximum")
            if low is not None and field.minimum is not None and field.minimum < low:
                raise TuningError(
                    f"{field.id}: minimum is below the tool's bound {low}"
                )
            if high is not None and field.maximum is not None and field.maximum > high:
                raise TuningError(
                    f"{field.id}: maximum is above the tool's bound {high}"
                )
            if integer:
                spec["step"] = field.step if field.step is not None else 1
                bounds = (spec["step"], field.minimum, field.maximum)
                if any(v is not None and not float(v).is_integer() for v in bounds):
                    raise TuningError(
                        f"{field.id} is an integer: minimum, maximum and step must be "
                        "whole"
                    )

        recommended = field.suggested
        if recommended is not None:
            recommended = coerce_value(spec, recommended, label=f"{field.id} suggested")

        current = base[field.tool].get(field.argument, schema_value(prop, "default"))
        if current is None:
            if recommended is None:
                raise TuningError(
                    f"{field.id} ran with its automatic default, so there is no "
                    "current value. Pass `suggested` with the effective value the tool "
                    "reported, or your recommendation."
                )
            current = recommended
        elif spec["kind"] == "select":
            current = coerce_value(spec, current, label=f"{field.id} current value")
        elif (field.minimum is not None and current < field.minimum) or (
            field.maximum is not None and current > field.maximum
        ):
            raise TuningError(
                f"{field.id} currently is {current}, outside "
                f"{format_bounds(spec)}; widen the range to include it."
            )

        specs.append(spec)
        values[field.id] = current
        suggested[field.id] = recommended if recommended is not None else current

    return specs, steps, values, suggested


def present_tuning(chat_id, db, arguments, turn_state) -> dict:
    """`offer_parameter_tuning`: persist a panel for the pipeline that just ran."""
    try:
        form = TuningForm.model_validate(arguments)
    except ValidationError as error:
        return {"error": readable_error(error)}
    chat = for_update(db, db.query(models.Chat).filter_by(id=chat_id)).one()
    try:
        fields, steps, values, suggested = _build(
            form,
            turn_state,
            chat.network_id,
            _earlier_calls(db, chat_id, form.tools),
            db=db,
        )
    except TuningError as error:
        db.commit()  # release the chat lock before the turn awaits again
        return {"error": str(error)}

    db.query(models.ParameterTuning).filter_by(chat_id=chat_id, status="active").update(
        {"status": "superseded"}
    )
    row = models.ParameterTuning(
        id=str(uuid4()),
        chat_id=chat_id,
        network_id=chat.network_id,
        specification={"question": form.question, "fields": fields},
        steps=steps,
        values=values,
        initial_values=dict(values),
        suggested_values=suggested,
        history=[],
        status="active",
        activated_tools=sorted(turn_state.get("enabled_tool_names") or ()),
    )
    db.add(row)
    db.commit()

    # The words the user answers with in this same turn are handled here too.
    catalog = turn_state.get("tool_catalog")
    if catalog is not None:
        catalog.activate([APPLY_TOOL], turn_state)
    return {"parameter_tuning": serialize_tuning(row, chat.network_id)}


def serialize_tuning(row, active_network_id) -> dict:
    status = row.status
    if status == "active" and row.network_id != active_network_id:
        status = "expired"
    return {
        "id": row.id,
        "chat_id": row.chat_id,
        "network_id": row.network_id,
        "status": status,
        "question": row.specification["question"],
        "fields": row.specification["fields"],
        "steps": row.steps,
        "values": row.values,
        "initial_values": row.initial_values,
        "suggested_values": row.suggested_values,
        "history": (row.history or [])[-MAX_HISTORY:],
        "last_result": row.last_result,
        "last_applied_at": row.last_applied_at.isoformat()
        if row.last_applied_at
        else None,
    }


def active_tuning(db, chat_id, network_id):
    return (
        db.query(models.ParameterTuning)
        .filter_by(chat_id=chat_id, network_id=network_id, status="active")
        .order_by(models.ParameterTuning.created_at.desc())
        .first()
    )


def confirm(chat, db, tuning_id, content: str):
    """Confirm a tuning panel. Called under the chat row lock.

    Returns:
        The user message text, or None on retry.
    """
    row = for_update(
        db, db.query(models.ParameterTuning).filter_by(id=tuning_id, chat_id=chat.id)
    ).first()
    if row is None:
        raise LookupError("Tuning panel not found in this chat")
    if row.status == "confirmed":
        return None
    if row.status != "active" or row.network_id != chat.network_id:
        raise ValueError("This tuning panel is no longer active")
    row.status = "confirmed"
    row.confirmed_at = datetime.now(timezone.utc)
    lines = [(content or "").strip() or row.specification["question"]]
    lines += [f"{param} = {format_value(value)}" for param, value in row.values.items()]
    return "\n".join(lines)


def latest_confirmed(db, chat_id, network_id):
    return (
        db.query(models.ParameterTuning)
        .filter_by(chat_id=chat_id, network_id=network_id, status="confirmed")
        .order_by(models.ParameterTuning.confirmed_at.desc())
        .first()
    )
