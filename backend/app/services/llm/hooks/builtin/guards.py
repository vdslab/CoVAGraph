"""PRE_TOOL safety guards.

These enforce, as mechanism, three rules that previously existed only as prose
in the system prompt — and that a model could therefore skip:

- attributes must exist before you style by them,
- some computations are too expensive to run on a large graph,
- stop retrying after repeated identical calls or repeated failures.

`guard_network_ownership` is different in kind: it is the authorization check
for every network the agent touches, and it fails closed.

A denied call is not an exception. The engine records
`{"error": ..., "blocked_by": ...}` as the tool result, so the model reads the
reason and corrects itself on the next iteration.
"""

import difflib
import json
import os
from typing import Any, Dict, List, Optional, Set

import jsonschema

from app.core.logging import get_logger
from app.services import network_access
from common import models

from ...local_tools import is_local_tool
from ...tool_catalog import DEPRECATED_TOOL_NAMES
from .. import dbinfo
from ..registry import hook
from ..types import HookContext, HookEvent, ToolCallDecision
from .normalize import attribute_arg, resolve_attribute

logger = get_logger(__name__)


def _schema_problem(schema: Dict[str, Any], args: Dict[str, Any]) -> Optional[str]:
    """The first way `args` breaks the tool's JSON schema, or None if it fits."""
    try:
        validator = jsonschema.Draft202012Validator(schema or {})
        error = next(iter(validator.iter_errors(args or {})), None)
    except jsonschema.SchemaError:
        return "its schema could not be checked"
    if error is None:
        return None
    where = ".".join(str(part) for part in error.absolute_path)
    return f"{where}: {error.message}" if where else error.message


@hook(HookEvent.PRE_TOOL, tools="*", priority=40, name="guard_tool_is_exposed")
def guard_tool_is_exposed(ctx: HookContext) -> Optional[ToolCallDecision]:
    """Check normalized MCP arguments before dispatch, even for visible tools.

    A well-formed call to a real tool runs, and the tool stays exposed: making
    the model search for a tool it already called correctly cost a round each
    time, and such deferrals were a fifth of all tool calls. A call that does
    not fit the tool's schema is deferred, since the model never saw it.
    """
    presented = ctx.turn_state.get("presented_tool_names")
    if presented is None:
        return None
    catalog = ctx.turn_state.get("tool_catalog")
    if catalog is None or not catalog.names:
        return None
    if ctx.tool_name in presented:
        definition = catalog.get(ctx.tool_name)
        if definition and not is_local_tool(ctx.tool_name):
            problem = _schema_problem(definition.parameters, ctx.args)
            if problem:
                if ctx.tool_name == "visualization_highlight":
                    active = catalog.active_names(ctx.turn_state)
                    setters = [
                        name
                        for name in active
                        if name
                        in {
                            "visualization_set_node_color",
                            "visualization_set_node_size",
                        }
                    ]
                    alternative = ", ".join(setters) or "skill_load('visual-encoding')"
                    return ToolCallDecision.deny(
                        f"Highlight did not run: {problem[:250]}. "
                        "For selected nodes pass node_ids only, omit color to keep "
                        "the current colors or pass one hex string such as #e15759. "
                        "Omit unused options. For attribute-based color or size "
                        f"use {alternative} instead of repeating highlight."
                    )
                return ToolCallDecision.deny(
                    f"'{ctx.tool_name}' did not run: {problem[:350]}. "
                    "Correct the arguments using the visible schema. Omit unused "
                    "optional arguments. Never guess a missing attribute."
                )
        return None
    # Deprecated tools are hidden from tool_search; never expose one by name.
    if ctx.tool_name in catalog.names and ctx.tool_name not in DEPRECATED_TOOL_NAMES:
        problem = _schema_problem(catalog.get(ctx.tool_name).parameters, ctx.args)
        if problem is None:
            catalog.activate([ctx.tool_name], ctx.turn_state)
            return None
        return ToolCallDecision.defer(
            f"'{ctx.tool_name}' exists but was not exposed in the current model "
            f"request, and this call does not match its parameters ({problem}). "
            "Load a skill that relates to it or call tool_search with its exact "
            "name to see them, then call it in a later response. Once exposed it "
            "stays callable for the rest of this turn, including after an "
            "ask_user answer."
        )
    similar = catalog.similar_names(ctx.tool_name)
    hint = f" Similar live names: {', '.join(similar)}." if similar else ""
    return ToolCallDecision.defer(
        f"'{ctx.tool_name}' is not in the live tool catalogue. Use tool_search "
        f"with a capability or domain prefix and choose a returned live name.{hint}"
    )


@hook(HookEvent.PRE_TOOL, tools="*", priority=43, name="guard_unknown_arguments")
def guard_unknown_arguments(ctx: HookContext) -> Optional[ToolCallDecision]:
    """Deny a call that names a parameter the tool does not have.

    The tool servers drop unknown keyword arguments, so a misnamed filter ran
    with its default and answered a different question: `node_filter` with
    `attribute`/`value` instead of `conditions` listed every node as matching
    (chat 311, ADR 0067). Runs after normalization, which only adds parameters
    the schema declares.
    """
    catalog = ctx.turn_state.get("tool_catalog")
    if catalog is None or not isinstance(ctx.args, dict):
        return None
    definition = catalog.get(ctx.tool_name)
    schema = (definition.parameters or {}) if definition else {}
    properties = schema.get("properties")
    if not isinstance(properties, dict) or schema.get("additionalProperties") is True:
        return None
    unknown = sorted(name for name in ctx.args if name not in properties)
    if not unknown:
        return None
    if ctx.tool_name == "visualization_generate":
        targets = []
        if "color_mapping" in unknown:
            mapping = ctx.args["color_mapping"]
            scopes = [
                k
                for k in ("node", "edge")
                if isinstance(mapping, dict) and k in mapping
            ]
            targets.extend(
                f"visualization_set_{key}_color" for key in scopes or ("node", "edge")
            )
        if "size_mapping" in unknown:
            targets.append("visualization_set_node_size")
        available = [name for name in targets if name in catalog.names]
        if available:
            catalog.activate(available, ctx.turn_state)
            return ToolCallDecision.deny(
                "visualization_generate only redraws saved styles. "
                f"Unsupported: {', '.join(unknown)}. "
                f"Nothing ran. In the next response use {', '.join(available)} "
                "with attribute (and scale_type for color, CATEGORICAL for groups). "
                "Style tools draw automatically. Do not repeat the redraw."
            )
    hints = []
    for name in unknown:
        close = difflib.get_close_matches(name, list(properties), n=1)
        if close:
            hints.append(f"'{name}' → '{close[0]}'?")
    hint = f" Did you mean: {', '.join(hints)}" if hints else ""
    return ToolCallDecision.deny(
        f"'{ctx.tool_name}' has no parameter {', '.join(repr(n) for n in unknown)}, "
        "so nothing ran: an ignored argument would silently change the result. "
        f"Its parameters are: {', '.join(sorted(properties))}.{hint} Read the "
        "parameter descriptions and call it again with those names."
    )


# Tools the agent may never call: they read across every user's networks.
CROSS_TENANT_TOOLS = {
    "network_list_all": (
        "it lists every user's networks. This chat works on one network tree; "
        "use the active network or a subgraph created in this chat."
    ),
}


# How an argument that names a network ends: `network_id`, `source_network_id`,
# `subgraph_id` (a subgraph is a network).
NETWORK_ARGUMENT_SUFFIXES = ("network_id", "subgraph_id")


def _network_id_args(args: Dict[str, Any]) -> Dict[str, Any]:
    """Every argument naming a network."""
    return {
        k: v
        for k, v in args.items()
        if k.endswith(NETWORK_ARGUMENT_SUFFIXES) and v is not None
    }


def _owns_network(ctx: HookContext, network_id: int) -> bool:
    """Whether the chat's owner owns `network_id`, memoized for the turn."""
    owned = ctx.turn_state.setdefault("_owned_networks", {})
    if network_id not in owned:
        user_id = ctx.db.get(models.Chat, ctx.chat_id).user_id
        owned[network_id] = network_access.verify_network_access(
            network_id, user_id, ctx.db
        )
    return owned[network_id]


@hook(HookEvent.PRE_TOOL, tools="*", priority=41, name="guard_network_ownership")
def guard_network_ownership(ctx: HookContext) -> Optional[ToolCallDecision]:
    """Refuse any call on a network the chat's owner does not own.

    networkx-api has no authorization of its own and trusts every `network_id`
    it is given, and the model can be told any ID. This is the only check
    between the two, so unlike other hooks it fails *closed*: an error while
    checking is a denial.
    """
    if is_local_tool(ctx.tool_name):
        return None
    if ctx.tool_name in CROSS_TENANT_TOOLS:
        return ToolCallDecision.deny(
            f"'{ctx.tool_name}' is not available to the agent: "
            f"{CROSS_TENANT_TOOLS[ctx.tool_name]}"
        )

    try:
        targets = _network_id_args(ctx.args)
        for name, value in targets.items():
            network_id = int(value)
            if not _owns_network(ctx, network_id):
                return ToolCallDecision.deny(
                    f"Network {network_id} ({name}) does not exist or belongs to "
                    "another user. Work on the active network or on a subgraph "
                    "created in this chat."
                )
    except Exception as e:
        logger.exception(f"Network ownership check failed for {ctx.tool_name}: {e}")
        return ToolCallDecision.deny(
            "Could not verify access to the requested network; the call was refused."
        )
    return None


def _env_int(name: str, default: int) -> int:
    try:
        return int(os.getenv(name) or default)
    except ValueError:
        logger.warning(f"{name} is not an integer; falling back to {default}")
        return default


def _env_flag(name: str, default: bool = True) -> bool:
    raw = os.getenv(name)
    if raw is None:
        return default
    return raw.strip().lower() not in ("0", "false", "no", "off")


# How many times the same tool may be called with identical arguments in one
# turn before the call is refused.
MAX_IDENTICAL_CALLS = _env_int("AGENT_MAX_IDENTICAL_CALLS", 3)

# How many failures of the same tool end the turn.
MAX_TOOL_FAILURES = _env_int("AGENT_MAX_TOOL_FAILURES", 3)


def _fingerprint(tool_name: str, args: Dict[str, Any]) -> str:
    try:
        return f"{tool_name}:{json.dumps(args, sort_keys=True, default=str)}"
    except (TypeError, ValueError):  # Mixed-type keys, or a circular value.
        return f"{tool_name}:{sorted(map(str, args))}"


def _strings_in(value: Any) -> Set[str]:
    if isinstance(value, str):
        return {value}
    if isinstance(value, dict):
        value = list(value.values())
    if isinstance(value, (list, tuple)):
        return set().union(*map(_strings_in, value))
    return set()


# Tools whose scope must be the network on screen (ADR 0053). Creating a
# subgraph from another network, switching to one, and highlighting a subgraph
# on its ancestor (that ancestor is on screen) are not restricted.
_SCOPED_PREFIXES = ("analysis_", "layout_", "visualization_")
_UNSCOPED = {"visualization_switch_network"}


@hook(HookEvent.PRE_TOOL, tools="*", priority=42, name="guard_scope_is_shown_network")
def guard_scope_is_shown_network(ctx: HookContext) -> Optional[ToolCallDecision]:
    """Refuse analysis, layout or styling of a network that is not on screen.

    The analysis scope is always the shown network: a result computed on a
    network the user cannot see has no visible meaning, and styling one changes
    nothing on screen. `visualization_switch_network` moves the screen first.
    """
    name = ctx.tool_name or ""
    if name in _UNSCOPED or not name.startswith(_SCOPED_PREFIXES):
        return None
    requested = ctx.args.get("network_id")
    shown = ctx.turn_state.get("network_id") or ctx.network_id
    if not isinstance(requested, int) or not shown or requested == shown:
        return None
    return ToolCallDecision.deny(
        f"Network {requested} is not on screen; network {shown} is. Analyses, "
        f"layouts and styles apply to the network on screen. To work on network "
        f"{requested}, first call visualization_switch_network(network_id="
        f"{requested}); to work on what is shown, use network_id={shown}."
    )


@hook(HookEvent.PRE_TOOL, tools="*", priority=40, name="guard_repeat_call")
def guard_repeat_call(ctx: HookContext) -> Optional[ToolCallDecision]:
    """Refuse the Nth identical call in a turn.

    Runs after the normalizers so the fingerprint is taken over the arguments
    that would actually execute, not the model's raw ones. A call that reads
    an attribute recomputed since is not a repeat: comparing three groupings
    recolors by the same attribute three times.
    """
    fp = _fingerprint(ctx.tool_name or "", ctx.args)
    named = _strings_in(ctx.args)
    scope = ctx.args.get("network_id", ctx.network_id)
    for (network_id, attribute), revision in sorted(
        ctx.turn_state.get("attribute_revisions", {}).items(), key=str
    ):
        if network_id == scope and attribute in named:
            fp += f":{attribute}_revision={revision}"
    if ctx.tool_name == "visualization_generate":
        network_id = ctx.args.get("network_id", ctx.network_id)
        revision = ctx.turn_state.get("layout_revisions", {}).get(network_id, 0)
        fp += f":layout_revision={revision}"
    counts = ctx.turn_state.setdefault("call_counts", {})
    counts[fp] = counts.get(fp, 0) + 1

    if counts[fp] < MAX_IDENTICAL_CALLS:
        return None

    return ToolCallDecision.deny(
        f"'{ctx.tool_name}' has already been called {counts[fp] - 1} times this "
        f"turn with identical arguments. Repeating it will return the same result. "
        f"Use the result you already have, change the arguments, or explain to the "
        f"user why you cannot proceed."
    )


# Tools whose cost grows faster than linearly. `mitigation_arg`, when present,
# is a parameter that makes the call tractable; supplying it lifts the block.
EXPENSIVE_TOOLS: Dict[str, Dict[str, Optional[str]]] = {
    "analysis_betweenness_centrality": {
        "complexity": "O(N*M)",
        "mitigation_arg": "k",
        "advice": (
            "pass k=500 (or another value well below the node count) to compute an "
            "approximation from sampled pivot nodes"
        ),
    },
    "analysis_closeness_centrality": {
        "complexity": "O(N*M)",
        "mitigation_arg": None,
        "advice": (
            "use analysis_harmonic_centrality only after shrinking the network, "
            "analysis_degree_centrality or analysis_pagerank instead, or extract a "
            "smaller subgraph first (a k-core or the largest component, with "
            "subgraph_extract_filter on core_number or connected_component)"
        ),
    },
    "analysis_harmonic_centrality": {
        "complexity": "O(N*M)",
        "mitigation_arg": None,
        "advice": (
            "use analysis_degree_centrality or analysis_pagerank instead, or "
            "extract a smaller subgraph first"
        ),
    },
    "analysis_edge_betweenness": {
        "complexity": "O(N*M)",
        "mitigation_arg": "k",
        "advice": (
            "pass k=500 (or another value well below the node count) to compute an "
            "approximation from sampled source nodes"
        ),
    },
    "analysis_structural_holes": {
        "complexity": "quadratic in node degree, summed over all nodes",
        "mitigation_arg": None,
        "advice": (
            "use analysis_betweenness_centrality with k to find brokers, or "
            "extract a smaller subgraph first"
        ),
    },
    "layout_kamada_kawai": {
        "complexity": (
            "O(N^2) in both time and memory (it builds a dense N x N distance matrix)"
        ),
        "mitigation_arg": None,
        "advice": (
            "use layout_forceatlas2 or layout_spring, which scale to graphs this size"
        ),
    },
}


@hook(HookEvent.PRE_TOOL, tools="*", priority=50, name="guard_expensive_computation")
def guard_expensive_computation(ctx: HookContext) -> Optional[ToolCallDecision]:
    """Block super-linear computations on graphs above a node threshold.

    Without this, a betweenness-centrality call on a large graph occupies the
    turn until it finishes: the MCP call limit (`MCP_CALL_TIMEOUT`) is long so
    heavy layouts survive, and networkx-api keeps computing past it anyway. The
    user sees a hung chat rather than an explanation.

    Escape hatches, both environment-level: raise
    `AGENT_EXPENSIVE_NODE_THRESHOLD`, or set
    `AGENT_EXPENSIVE_GUARD_ENABLED=0` to disable the guard entirely.
    """
    spec = EXPENSIVE_TOOLS.get(ctx.tool_name or "")
    if not spec:
        return None
    if not _env_flag("AGENT_EXPENSIVE_GUARD_ENABLED", True):
        return None

    threshold = _env_int("AGENT_EXPENSIVE_NODE_THRESHOLD", 2000)
    network_id = (
        ctx.args.get("network_id") or ctx.turn_state.get("network_id") or ctx.network_id
    )
    node_count, edge_count = dbinfo.cached_graph_size(
        ctx.turn_state, ctx.db, network_id
    )

    if node_count <= threshold:
        return None

    mitigation = spec.get("mitigation_arg")
    if mitigation and ctx.args.get(mitigation) is not None:
        logger.info(
            f"{ctx.tool_name} allowed on {node_count} nodes: "
            f"mitigation '{mitigation}' supplied"
        )
        return None

    return ToolCallDecision.deny(
        f"'{ctx.tool_name}' is {spec['complexity']} and this network has "
        f"{node_count} nodes and {edge_count} edges, above the safe limit of "
        f"{threshold}. Running it would block the conversation for a long time. "
        f"Instead, {spec['advice']}. "
        f"Tell the user which alternative you chose and why."
    )


@hook(HookEvent.PRE_TOOL, tools="*", priority=60, name="guard_attribute_exists")
def guard_attribute_exists(ctx: HookContext) -> Optional[ToolCallDecision]:
    """Refuse styling/filtering by an attribute the network does not have.

    `normalize_attribute_case` has already fixed pure case differences, so
    anything still unresolved is either a genuinely absent attribute or an
    ambiguous case-insensitive match. Both need the user or a lookup, not a
    guess.
    """
    tool_name = ctx.tool_name or ""
    arg_name = attribute_arg(tool_name, ctx.args)
    if not arg_name:
        return None

    requested = ctx.args[arg_name]
    resolved, known = resolve_attribute(ctx, tool_name, requested)

    if resolved is not None:
        return None

    if not known:
        # resolve_attribute only returns None with a non-empty candidate list.
        return None

    ambiguous = [name for name in known if name.lower() == requested.lower()]
    if len(ambiguous) > 1:
        return ToolCallDecision.deny(
            f"'{requested}' matches more than one attribute on this network "
            f"({', '.join(sorted(ambiguous))}) and differs only by case. Ask the "
            f"user which one they mean rather than picking one."
        )

    if arg_name in ("metric", "rank_by"):
        return ToolCallDecision.defer(
            f"Ranking was deferred because '{requested}' is not an attribute of "
            f"this network yet. Available: {_format_candidates(known)}. Run the "
            "matching analysis_* tool first; it saves the attribute and states "
            f"the exact name in its result. Then call {tool_name} again."
        )

    return ToolCallDecision.deny(
        f"'{requested}' is not an attribute of this network, so '{tool_name}' "
        f"cannot use it. Available: {_format_candidates(known)}. "
        f"Pick the correct name, or ask the user if none of these is what they meant."
    )


_SIBLING_NODE_CHANNEL = {
    "visualization_set_node_color": "visualization_set_node_size",
    "visualization_set_node_size": "visualization_set_node_color",
}


@hook(
    HookEvent.PRE_TOOL,
    tools="visualization_set_*",
    priority=45,
    name="guard_channel_overwrite",
)
def guard_channel_overwrite(ctx: HookContext) -> Optional[ToolCallDecision]:
    """Stop a channel from being re-pointed at a second attribute in one turn.

    Each channel holds one attribute, so calling the same `set_*` tool twice
    with different attributes discards the first mapping. Between two user
    messages there is no reason to want that: the model is trying to show two
    variables and is putting both on the same channel because the other
    channel's tool is not currently exposed. Deny, and expose the sibling so
    the correction is one call away.
    """
    tool_name = ctx.tool_name or ""
    previous = (ctx.turn_state.get("styled_channels") or {}).get(tool_name)
    attribute = (ctx.args or {}).get("attribute")
    if not previous or not attribute or previous == attribute:
        return None

    sibling = _SIBLING_NODE_CHANNEL.get(tool_name)
    catalog = ctx.turn_state.get("tool_catalog")
    if sibling and catalog is not None:
        catalog.activate([sibling], ctx.turn_state)
    alternative = (
        f" To show both variables, leave this channel on `{previous}` and put "
        f"`{attribute}` on another one — `{sibling}` is now available."
        if sibling
        else ""
    )
    return ToolCallDecision.deny(
        f"`{tool_name}` already encodes `{previous}` in this turn. Calling it "
        f"again with `{attribute}` would replace that mapping, not add to it, "
        f"and the first encoding would be lost.{alternative}"
    )


@hook(
    HookEvent.PRE_TOOL,
    tools="ask_user",
    priority=66,
    name="guard_question_needs_prose",
)
def guard_question_needs_prose(ctx: HookContext) -> Optional[ToolCallDecision]:
    """A form with no accompanying text is a menu the user cannot judge.

    `ask_user` ends the turn, so whatever the model wrote alongside the call is
    the only explanation the user gets. When it wrote nothing, the chat shows a
    bare set of options: no statement of what each one would draw, what it would
    reveal, or what has to be computed first. The prompt asks for that prose; a
    small model routinely skips it, which is the case a hook exists for.

    Deferred at most once per turn. If the model comes back with a form and still
    no text, the form is better than another round trip.
    """
    if ctx.turn_state.get("assistant_text_so_far", "").strip():
        return None
    if ctx.turn_state.get("question_prose_deferred"):
        return None
    ctx.turn_state["question_prose_deferred"] = True
    return ToolCallDecision.defer(
        "This question would reach the user with no explanation: you have written "
        "no text in this turn, and ask_user ends the turn. Write the explanation "
        "as ordinary text first — one or two sentences on what the data supports "
        "and what the choice decides — then call ask_user again in that same "
        "response, with what each option would calculate and show in "
        "option_details, in the user's language."
    )


def _without_layout_coordinates(names: List[str]) -> List[str]:
    """Drop the `{layout}_x` / `{layout}_y` pairs layouts store as node attributes.

    They are internal coordinate storage, never something to style by, and on a
    network with several computed layouts they outnumber the real attributes —
    burying the name the model is actually looking for. A name is only dropped
    when its counterpart exists, so a genuine user attribute called `pos_x`
    survives unless the data also has `pos_y`.
    """
    present = set(names)
    coordinates = {
        name
        for name in names
        if (name.endswith("_x") and f"{name[:-2]}_y" in present)
        or (name.endswith("_y") and f"{name[:-2]}_x" in present)
    }
    return [name for name in names if name not in coordinates]


def _format_candidates(names: List[str], limit: int = 40) -> str:
    ordered = sorted(_without_layout_coordinates(names))
    if not ordered:
        return "(none)"
    if len(ordered) <= limit:
        return ", ".join(ordered)
    return ", ".join(ordered[:limit]) + f", ... (+{len(ordered) - limit} more)"


@hook(HookEvent.TOOL_ERROR, tools="*", priority=50, name="guard_consecutive_failures")
def guard_consecutive_failures(ctx: HookContext) -> None:
    """End the turn once the same tool has failed MAX_TOOL_FAILURES times in it.

    The prompt has always said "if you fail 3 times, stop and report"; nothing
    enforced it, so a model could burn the whole iteration budget retrying. The
    loop reads `should_abort` and reports the reason to the user. A success in
    between does not reset the count.
    """
    tool_name = ctx.tool_name or "unknown"
    failures = ctx.turn_state.setdefault("failure_counts", {})
    failures[tool_name] = failures.get(tool_name, 0) + 1

    if failures[tool_name] < MAX_TOOL_FAILURES:
        return

    ctx.abort_turn(
        f"'{tool_name}' failed {failures[tool_name]} times in this turn. "
        f"Last error: {ctx.error}"
    )
    logger.warning(f"Turn aborted: {tool_name} failed {failures[tool_name]} times")
