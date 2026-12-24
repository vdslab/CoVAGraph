"""Observability: per-turn tallies and cache invalidation.

The tallies are what make the rest of the hook system inspectable — without
them, a denied call looks identical to a call the model never made. They are
also the measurement surface for evaluating the Skills change (see the token
comparison in the plan), since TURN_END reports iteration count per turn.
"""

import re
from typing import Any, List

from app.core.logging import get_logger

from ... import drawing
from .. import dbinfo
from ..registry import hook
from ..types import HookContext, HookEvent

logger = get_logger(__name__)

# Tools that write new node/edge attributes, invalidating the memoized attribute
# name lists that `guard_attribute_exists` reads. `analysis_*` saves metrics
# (e.g. `pagerank`, `louvain_community`) and `layout_*` saves `{name}_x`/`_y`.
_ATTRIBUTE_CREATING_PATTERNS = ("analysis_", "layout_")
_PREPARATION_TOOLS = frozenset({"skill_load", "tool_search"})
_READ_ONLY_LAYOUT_TOOLS = frozenset({"layout_profile", "layout_suggest_parameters"})
_SAVED_ATTRIBUTE = re.compile(r"\bsaved (?:as )?'([^']+)'", re.IGNORECASE)


def _saved_attributes(result: Any) -> List[str]:
    """Names of the attributes an `analysis_*` receipt says it wrote."""
    if not isinstance(result, dict):
        return _SAVED_ATTRIBUTE.findall(result) if isinstance(result, str) else []
    names = list(result.get("saved_attributes") or [])
    if result.get("saved_attribute"):
        names.append(result["saved_attribute"])
    content = result.get("content")
    if isinstance(content, str):
        names.extend(_SAVED_ATTRIBUTE.findall(content))
    return names


@hook(HookEvent.POST_TOOL, tools="*", priority=90, name="audit_tool_success")
def audit_tool_success(ctx: HookContext) -> None:
    tool_name = ctx.tool_name or ""
    if tool_name in _PREPARATION_TOOLS:
        ctx.turn_state["preparation_tools_run"] = (
            ctx.turn_state.get("preparation_tools_run", 0) + 1
        )
    else:
        ctx.turn_state["tools_run"] = ctx.turn_state.get("tools_run", 0) + 1

    if tool_name.startswith(_ATTRIBUTE_CREATING_PATTERNS):
        # A metric or layout attribute may have just appeared; make the next
        # attribute check re-read the database rather than trust a stale list.
        dbinfo.invalidate_attributes(ctx.turn_state)

    if tool_name.startswith("layout_") and tool_name not in _READ_ONLY_LAYOUT_TOOLS:
        # The same render arguments now draw different stored coordinates.
        network_id = ctx.args.get("network_id", ctx.network_id)
        revisions = ctx.turn_state.setdefault("layout_revisions", {})
        revisions[network_id] = revisions.get(network_id, 0) + 1

    if tool_name.startswith("analysis_"):
        # Calls that read this attribute now see different values.
        network_id = ctx.args.get("network_id", ctx.network_id)
        revisions = ctx.turn_state.setdefault("attribute_revisions", {})
        undrawn = ctx.turn_state.setdefault("undrawn_attributes", set())
        for name in _saved_attributes(ctx.result):
            key = (network_id, name)
            revisions[key] = revisions.get(key, 0) + 1
            undrawn.add(key)
    elif drawing.is_receipt(ctx.result) or drawing.is_drawing(ctx.result):
        # The canvas now shows every value computed so far.
        drawn_id = ctx.result.get("network_id")
        ctx.turn_state["undrawn_attributes"] = {
            key
            for key in ctx.turn_state.get("undrawn_attributes", set())
            if key[0] != drawn_id
        }

    # Study counts (ADR 0069): panels put in front of the user, and panel
    # changes the agent carried out from the user's words.
    result = ctx.result if isinstance(ctx.result, dict) else {}
    if tool_name == "offer_parameter_tuning" and result.get("parameter_tuning"):
        ctx.turn_state["tuning_offered"] = ctx.turn_state.get("tuning_offered", 0) + 1
    if tool_name == "apply_parameter_tuning" and "error" not in result:
        ctx.turn_state["tuning_applied"] = ctx.turn_state.get("tuning_applied", 0) + 1

    # A tool that succeeded clears that tool's failure streak, so three failures
    # spread across a recovered turn do not abort it.
    failures = ctx.turn_state.get("failure_counts", {})
    if tool_name in failures:
        failures.pop(tool_name, None)


@hook(
    HookEvent.POST_TOOL,
    tools="visualization_set_*",
    priority=90,
    name="audit_styled_channel",
)
def audit_styled_channel(ctx: HookContext) -> None:
    """Remember which attribute each visual channel carries, for this turn.

    `guard_channel_overwrite` reads it. Recorded on success only: a call that
    was denied or failed changed nothing, so it must not look like an encoding
    the next call would destroy.
    """
    attribute = (ctx.args or {}).get("attribute")
    if attribute:
        ctx.turn_state.setdefault("styled_channels", {})[ctx.tool_name] = attribute


@hook(HookEvent.TOOL_ERROR, tools="*", priority=90, name="audit_tool_error")
def audit_tool_error(ctx: HookContext) -> None:
    ctx.turn_state["tools_failed"] = ctx.turn_state.get("tools_failed", 0) + 1
    logger.info(f"Tool '{ctx.tool_name}' failed: {ctx.error}")


@hook(HookEvent.TURN_END, priority=100, name="audit_turn_summary")
def audit_turn_summary(ctx: HookContext) -> None:
    ts = ctx.turn_state
    logger.info(
        "Turn summary (chat=%s network=%s): iterations=%s/%s tools_run=%s "
        "preparation=%s searches=%s blocked=%s deferred=%s modified=%s failed=%s "
        "hook_errors=%s exposed_tools=%s restored_tools=%s definition_bytes=%s "
        "aborted=%s presentation=%s answer_channel=%s asked_user=%s "
        "tuning_offered=%s tuning_applied=%s",
        ctx.chat_id,
        ts.get("network_id") or ctx.network_id,
        ts.get("iteration"),
        ts.get("max_iterations"),
        ts.get("tools_run", 0),
        ts.get("preparation_tools_run", 0),
        ts.get("tool_searches", 0),
        ts.get("tools_blocked", 0),
        ts.get("tools_deferred", 0),
        ts.get("tools_modified", 0),
        ts.get("tools_failed", 0),
        ts.get("hook_errors", 0),
        len(ts.get("presented_tool_names", [])),
        len(ts.get("restored_tool_names", [])),
        ts.get("last_tool_definition_bytes", 0),
        ts.get("should_abort", False),
        ts.get("presentation_mode", "ui"),
        ts.get("answer_channel"),
        bool(ts.get("input_request")),
        ts.get("tuning_offered", 0),
        ts.get("tuning_applied", 0),
    )
    if ts.get("skills_loaded"):
        logger.info(f"Skills loaded this turn: {', '.join(ts['skills_loaded'])}")
    if ts.get("abort_reason"):
        logger.warning(f"Turn abort reason: {ts['abort_reason']}")
    if ctx.error:
        logger.warning(f"Turn failed (chat={ctx.chat_id}): {ctx.error}")
