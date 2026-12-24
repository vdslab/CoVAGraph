"""When to offer a tuning panel, and what the agent is told about the active one."""

import re
from datetime import datetime, timezone

from app.core.timeutil import as_utc
from common import models

from ..skills import registry as skill_registry
from .forms import format_bounds, format_value
from .scope import (
    APPLY_TOOL,
    MAX_HISTORY,
    OFFER_TOOL,
    is_rendering_tool,
    is_tunable_tool,
)


def offerable_pipeline(db, chat_id, network_id, user_text: str) -> list[str] | None:
    """The pipeline behind the current view, when the user asks to tune it.

    Only for requests that match the `parameter-tuning` skill: otherwise the
    offer tool stays behind progressive disclosure (ADR 0010). The pipeline is
    the last analysis/layout call on this view plus the visualization calls
    that followed it.
    """
    if _is_style_reset(user_text):
        # "戻して" also triggers parameter-tuning, but clearing a channel must
        # not foreground the previous set_* call as the operation to replay.
        return None
    if not any(s.name == "parameter-tuning" for s in skill_registry.suggest(user_text)):
        return None
    rows = (
        db.query(models.ToolExecution.tool_name, models.ToolExecution.arguments)
        .join(
            models.ChatMessage, models.ToolExecution.message_id == models.ChatMessage.id
        )
        .filter(
            models.ChatMessage.chat_id == chat_id,
            models.ToolExecution.status == "completed",
        )
        .order_by(models.ToolExecution.id)
        .all()
    )
    names = [
        name
        for name, arguments in rows
        if is_tunable_tool(name)
        and (arguments or {}).get("network_id", network_id) == network_id
    ]
    starts = [
        i for i, name in enumerate(names) if not name.startswith("visualization_")
    ]
    if not starts:
        return None
    after = [n for n in dict.fromkeys(names[starts[-1] + 1 :]) if is_rendering_tool(n)]
    return [names[starts[-1]], *after]


def _is_style_reset(user_text: str) -> bool:
    text = user_text.lower()
    return bool(
        re.search(
            r"reset|restore|default|uniform|初期|単色|解除|元の(?:色|サイズ|大きさ)",
            text,
        )
        and re.search(
            r"colou?r|size|style|highlight|色|サイズ|大きさ|スタイル|強調|ハイライト",
            text,
        )
    )


def offer_hint(pipeline: list[str]) -> str:
    return (
        "# Tunable View\n"
        f"The current view was drawn by {' → '.join(pipeline)}. If the user asks "
        "to change its parameters, change them from their words by re-running these "
        f"tools, and to make them adjustable call {OFFER_TOOL} with "
        f"tools={pipeline} (it reuses the arguments those calls ran with). Do not "
        "use ask_user for parameter values. Returning a visual channel to its "
        "default is not a parameter change: load visual-encoding for a reset "
        "instead of replaying this pipeline."
    )


_CHANGED_BY = {"form": "the user", "restore": "restoring an earlier display"}


def context_block(db, row) -> str:
    """What the agent must know about an active panel at the start of a turn.

    Marks panel changes as reported, so each is announced once.
    """
    steps = " → ".join(step["tool"] for step in row.steps)
    lines = [
        "# Active Parameter Tuning",
        f"Adjustable fields (id {row.id}) are attached to the current view. Pipeline, "
        f"re-run on every change: {steps}.",
        "Fields (current value; suggested value; explored range; low → high meaning):",
    ]
    for spec in row.specification["fields"]:
        current = row.values.get(spec["id"])
        suggested = row.suggested_values.get(spec["id"])
        detail = f"- {spec['id']} = {format_value(current)}"
        if suggested != current:
            detail += f"; suggested {format_value(suggested)} (not applied)"
        if spec["kind"] == "select":
            detail += f"; options {spec['options']}"
        else:
            detail += f"; range {format_bounds(spec)}"
        if spec.get("low_label") or spec.get("high_label"):
            detail += (
                f"; {spec.get('low_label') or '?'} → {spec.get('high_label') or '?'}"
            )
        lines.append(detail)

    history = (row.history or [])[-MAX_HISTORY:]
    if history:
        lines.append("Recent changes, oldest first:")
        for entry in history[-5:]:
            changed = ", ".join(
                f"{c['param']} {format_value(c['before'])} → {format_value(c['after'])}"
                for c in entry["changes"]
            )
            by = _CHANGED_BY.get(entry["source"], "you")
            lines.append(f"- {by}: {changed}")

    unreported = [
        entry
        for entry in history
        if entry["source"] == "form"
        and (row.reported_at is None or as_utc(entry["at"]) > as_utc(row.reported_at))
    ]
    if unreported:
        changed = "; ".join(
            f"{c['param']} {format_value(c['before'])} → {format_value(c['after'])}"
            for entry in unreported
            for c in entry["changes"]
        )
        lines.append(
            "Since your last reply the user changed these directly: "
            f"{changed}. The canvas already shows these values."
        )
    lines.append(
        f"To change any argument of these pipeline tools, including ones that are "
        f"not fields, call {APPLY_TOOL} with every change in one call, converting "
        "relative requests from the current value, range and history. Do not call "
        "the pipeline tools directly for such adjustments. Report parameter names "
        "with the before → after values it returns."
    )

    row.reported_at = datetime.now(timezone.utc)
    db.commit()
    return "\n".join(lines)


def unreported_confirmation(row) -> bool:
    """Whether the agent has yet to hear that the user confirmed `row`."""
    return row.confirmed_at is not None and (
        row.reported_at is None or as_utc(row.confirmed_at) > as_utc(row.reported_at)
    )


def confirmed_block(db, row) -> str:
    """What the agent must know on the turn after the user confirmed a panel.

    The confirmation message only lists the values, which reads as a request
    to apply them; they were applied when the user moved the controls, and the
    panel is closed (chat 311). Marks the confirmation as reported.
    """
    steps = " → ".join(step["tool"] for step in row.steps)
    values = ", ".join(
        f"{param} = {format_value(value)}" for param, value in row.values.items()
    )
    row.reported_at = datetime.now(timezone.utc)
    db.commit()
    return (
        "# Confirmed Parameter Tuning\n"
        f"The user confirmed {values} and closed the adjustment (id {row.id}). "
        f"The canvas already shows these values: {steps} ran with them before "
        f"the confirmation. Do not call {APPLY_TOOL} (it is closed) and do "
        "not re-run these tools for the same values. Acknowledge the chosen values "
        "briefly and continue with anything else the user asked."
    )
