"""Running one tool call: PRE_TOOL hooks, the call itself, and its SSE events.

The agent loop decides *which* calls run and records them in history; this
module decides *how* one runs. A local tool runs in-process, anything else over
MCP, and the outcome comes back as a `ToolOutcome` either way.
"""

from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Dict, List, NamedTuple, Optional

from sqlalchemy.exc import SQLAlchemyError

from app.core import database
from app.core.logging import get_logger

from . import emitters, hooks, local_tools, mcp_client
from .providers.types import FunctionCallData

logger = get_logger(__name__)


# Derived node attributes whose producer/consumer dependency can be identified
# without guessing. Models occasionally emit a read before its calculation in
# the same function-call batch; ordering that pair here avoids a recoverable but
# user-visible tool error while keeping the tools themselves atomic.
_ANALYSIS_OUTPUTS = {
    "analysis_degree_centrality": "degree_centrality",
    "analysis_betweenness_centrality": "betweenness_centrality",
    "analysis_closeness_centrality": "closeness_centrality",
    "analysis_eigenvector_centrality": "eigenvector_centrality",
    "analysis_katz_centrality": "katz_centrality",
    "analysis_pagerank": "pagerank",
    "analysis_core_number": "core_number",
    "analysis_triangles": "triangles",
    "analysis_harmonic_centrality": "harmonic_centrality",
    "analysis_clustering_coefficient": "clustering",
}

# Tools that read a ranked attribute, and the argument naming it.
_RANKED_READERS = {
    "node_get_top_ranked": "metric",
    "node_filter": "rank_by",
    "subgraph_extract_filter": "rank_by",
}


def order_tool_calls(function_calls: List[FunctionCallData]) -> List[FunctionCallData]:
    """Place known attribute producers before same-batch ranked reads.

    All unrelated calls retain their model-provided order. Other dependencies,
    such as layout followed by rendering, are made reliable by running the
    calls one at a time.
    """
    ordered = list(function_calls)
    index = 0
    while index < len(ordered):
        call = ordered[index]
        reads = _RANKED_READERS.get(call.name)
        metric = call.args.get(reads) if reads else None
        if not metric:
            index += 1
            continue

        producer_index = next(
            (
                candidate
                for candidate in range(index + 1, len(ordered))
                if _ANALYSIS_OUTPUTS.get(ordered[candidate].name) == metric
            ),
            None,
        )
        if producer_index is None:
            index += 1
            continue

        ordered.insert(index, ordered.pop(producer_index))
        index += 2

    return ordered


class ToolResult(NamedTuple):
    """What the tool itself returned, classified."""

    result: Any
    status: str  # "completed" or "failed"
    error: Optional[str]


@dataclass
class ToolOutcome:
    """One call after hooks and execution: what the model and the trace see."""

    name: str
    result: Any
    status: str  # "completed", "failed" or "deferred"
    error: Optional[str]
    started_at: datetime
    completed_at: datetime
    # The PRE_TOOL decision: action, hook_name, reason and, after a
    # modification, effective_args.
    decision: Dict[str, Any] = field(default_factory=dict)


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _bump(turn_state: Dict[str, Any], key: str) -> None:
    turn_state[key] = turn_state.get(key, 0) + 1


class ToolExecutor:
    def __init__(self, db: Any):
        self.db = db

    async def dispatch_hooks(
        self,
        event: hooks.HookEvent,
        *,
        tool_name: str,
        args: Dict[str, Any],
        chat_id: int,
        session: Any,
        queue: Any,
        turn_state: Dict[str, Any],
        result: Any = None,
        error: Optional[str] = None,
    ) -> Any:
        """Build a HookContext for a tool-scoped event and run the matching hooks."""
        ctx = hooks.build_context(
            event,
            chat_id=chat_id,
            network_id=turn_state.get("network_id") or 0,
            turn_state=turn_state,
            db=self.db,
            queue=queue,
            session=session,
            tool_name=tool_name,
            args=args,
            result=result,
            error=error,
        )
        if event is hooks.HookEvent.PRE_TOOL:
            return await hooks.registry.run_pre_tool(ctx)
        if event is hooks.HookEvent.POST_TOOL:
            return await hooks.registry.run_post_tool(ctx)
        if event is hooks.HookEvent.TOOL_ERROR:
            return await hooks.registry.run_tool_error(ctx)
        raise ValueError(f"{event} is not a tool-scoped hook event")

    async def run_with_events(
        self,
        name: str,
        args: Dict[str, Any],
        *,
        chat_id: int,
        session: Any,
        queue: Any,
        turn_state: Dict[str, Any],
        args_error: Optional[str] = None,
    ) -> ToolOutcome:
        """Run PRE_TOOL hooks, then the tool, emitting SSE events around it.

        A call whose arguments could not be parsed (`args_error`) is never run
        and reaches no PRE_TOOL hook: its error becomes the tool result, so the
        model resends the call instead of it running with empty arguments.
        """
        started_at = _now()
        await emitters.emit_tool_event(queue, name, "started", args)

        if args_error:
            reason = (
                f"The tool was not run: {args_error}. Call it again with its "
                "arguments as a single JSON object."
            )
            logger.info("Tool '%s' not run: %s", name, args_error)
            await emitters.emit_tool_event(queue, name, "failed", reason)
            return ToolOutcome(
                name,
                {"error": reason},
                "failed",
                reason,
                started_at,
                _now(),
                {"action": "deny", "hook_name": None, "reason": reason},
            )

        decision = await self.dispatch_hooks(
            hooks.HookEvent.PRE_TOOL,
            tool_name=name,
            args=dict(args),
            chat_id=chat_id,
            session=session,
            queue=queue,
            turn_state=turn_state,
        )
        record = {
            "action": decision.action,
            "hook_name": decision.hook_name,
            "reason": decision.reason,
        }

        def outcome(result, status, error) -> ToolOutcome:
            return ToolOutcome(name, result, status, error, started_at, _now(), record)

        if decision.action in {"deny", "defer"}:
            # The decision is handed back as a tool result so the model reads
            # the reason and can correct itself next iteration.
            reason = decision.reason or "This call was blocked by a policy hook."
            if decision.action == "defer":
                _bump(turn_state, "tools_deferred")
                logger.info(
                    "Tool '%s' deferred by %s: %s", name, decision.hook_name, reason
                )
                await emitters.emit_tool_event(queue, name, "deferred", reason)
                return outcome({"deferred": True, "reason": reason}, "deferred", None)

            _bump(turn_state, "tools_blocked")
            logger.info("Tool '%s' blocked by %s: %s", name, decision.hook_name, reason)
            await emitters.emit_tool_event(queue, name, "failed", reason)
            return outcome(
                {"error": reason, "blocked_by": decision.hook_name}, "failed", reason
            )

        effective_args = args
        modification_note = None
        if decision.action == "modify" and decision.args is not None:
            _bump(turn_state, "tools_modified")
            effective_args = decision.args
            modification_note = decision.reason
            record["effective_args"] = effective_args

        result, status, error = await self.run(
            name,
            effective_args,
            chat_id=chat_id,
            session=session,
            turn_state=turn_state,
            queue=queue,
        )
        # What actually ran, after normalization: a tuning panel re-runs these
        # arguments, never the model's original ones. See ADR 0016.
        turn_state.setdefault("executed_calls", []).append(
            {"name": name, "args": effective_args, "status": status}
        )

        # Tell the model when its arguments were adjusted, so it reports what
        # actually ran rather than what it asked for.
        if modification_note and status == "completed":
            base = result if isinstance(result, dict) else {"result": result}
            result = {**base, "_adjusted_arguments": modification_note}

        await emitters.emit_tool_event(queue, name, status, error)
        return outcome(result, status, error)

    async def run(
        self,
        name: str,
        args: Dict[str, Any],
        *,
        chat_id: int,
        session: Any,
        turn_state: Optional[Dict[str, Any]] = None,
        queue: Any = None,
    ) -> ToolResult:
        """Run the tool alone, with no hooks: locally or over MCP."""
        try:
            if local_tools.is_local_tool(name):
                context = local_tools.LocalToolContext(
                    chat_id=chat_id,
                    db=self.db,
                    turn_state=turn_state if turn_state is not None else {},
                    queue=queue,
                    session=session,
                )
                result = await local_tools.execute_local_tool(name, args, context)
            else:
                database.end_transaction(self.db)  # a layout may take minutes
                result = await mcp_client.execute_tool(
                    name,
                    args,
                    session=session,
                    on_wait=emitters.wait_reporter(queue),
                )
        except Exception as e:
            logger.exception("Tool execution failed: %s", e)
            if isinstance(e, SQLAlchemyError) and self.db is not None:
                # A failed statement (e.g. a row lock timeout) aborts the
                # transaction; the turn's session is unusable until rolled back.
                self.db.rollback()
            return ToolResult({"error": str(e)}, "failed", str(e))

        if isinstance(result, dict) and result.get("error"):
            return ToolResult(result, "failed", str(result["error"]))
        return ToolResult(result, "completed", None)
