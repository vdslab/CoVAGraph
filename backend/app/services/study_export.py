"""The record of study chats, from the database only (ADR 0072).

`chat_record` is everything one chat did, turn by turn; `summarize` counts it.
`FORMAT_VERSION` goes up when a key changes meaning or is removed.
"""

import hashlib
import re
import unicodedata
from collections import Counter
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Dict, Iterable, List, Optional

from sqlalchemy.orm import Session, undefer

from app.core.timeutil import as_utc
from app.services import view_versions
from app.services.llm.usage import PURPOSE_TITLE
from common import models

# 2: turns carry `trace` (ADR 0075) and `sent_via` (ADR 0076); tools carry
# `result` and `thought`; usage carries `calls`.
FORMAT_VERSION = 2

TOKENS = (
    "input_tokens",
    "output_tokens",
    "cached_input_tokens",
    "cache_write_tokens",
    "reasoning_tokens",
)
CHANNELS = ("card", "typed_number", "typed_free")
# An answered question from before the channel was stored, in a chat that
# offered both the card and typing.
UNKNOWN_CHANNEL = "card_or_typed_number"

_MEANING = (
    "Times are UTC. elapsed_ms is from storing the user's message to storing the "
    "reply; when reply_time_is_lower_bound is true the reply was stored later than "
    "reply_time. answer_channel_inferred marks a channel that was not stored but "
    "follows from the answer and the presentation mode. input_tokens include cache "
    "reads and writes; output_tokens include reasoning (ADR 0025). A tool's result "
    "is what the model saw; trace.events holds the whole turn as the agent ran it, "
    "including raw_result when the model saw less (ADR 0075). trace is null for "
    "turns from before that record existed. trace.system_prompt names an entry of "
    "system_prompts by its SHA-256."
)


# --- chat IDs in a form response ----------------------------------------------

_URL_ID = re.compile(r"/chat/(\d+)")
_URL = re.compile(r"https?://[^\s,、;]+|/chat/[^\s,、;]*")
_ID = re.compile(r"(?<![\d.])(\d+)(?:\.0+)?(?!\d|\.\d)")
_NONE = frozenset(
    {"", "なし", "無し", "無", "ない", "none", "no", "n/a", "na", "-", "ー"}
)
# The ID column is a 32-bit integer; a larger number is not a chat.
_MAX_ID = 2**31 - 1


@dataclass
class ParsedCell:
    """`unreadable` is true for text that is neither an ID nor "none"."""

    ids: List[int] = field(default_factory=list)
    unreadable: bool = False


def parse_chat_ids(cell: Optional[str]) -> ParsedCell:
    """The chat IDs in a response cell, in order, without repeats.

    Takes several IDs, full-width digits, "#12", "12.0" and chat URLs. Digits
    elsewhere in a URL (a port, another path) are not IDs.
    """
    text = unicodedata.normalize("NFKC", cell or "").strip()
    if text.lower().rstrip("。.") in _NONE:
        return ParsedCell()
    found = [(m.start(1), int(m.group(1))) for m in _URL_ID.finditer(text)]
    # Blanked rather than removed, so positions still give the order.
    rest = _URL.sub(lambda m: " " * len(m.group(0)), text)
    found += [(m.start(1), int(m.group(1))) for m in _ID.finditer(rest)]
    ids = list(dict.fromkeys(chat_id for _, chat_id in sorted(found)))
    return ParsedCell(ids, unreadable=not ids)


def existing_chats(db: Session, chat_ids: Iterable[int]) -> List[int]:
    """Those of `chat_ids` that are chats, in the order given."""
    wanted = [chat_id for chat_id in dict.fromkeys(chat_ids) if chat_id <= _MAX_ID]
    if not wanted:
        return []
    rows = db.query(models.Chat.id).filter(models.Chat.id.in_(wanted)).all()
    found = {row.id for row in rows}
    return [chat_id for chat_id in wanted if chat_id in found]


# --- one chat -----------------------------------------------------------------


def _iso(moment: Any) -> Optional[str]:
    return as_utc(moment).isoformat() if moment else None


def _ms(start: Optional[datetime], end: Optional[datetime]) -> Optional[int]:
    if start is None or end is None:
        return None
    return int((as_utc(end) - as_utc(start)).total_seconds() * 1000)


def _meta(message: models.ChatMessage) -> dict:
    # Replies that predate ToolExecution keep a list of steps here.
    return message.meta_data if isinstance(message.meta_data, dict) else {}


def _presented_id(tool: models.ToolExecution, key: str) -> Optional[str]:
    """The id of the question or panel a tool call put in front of the user."""
    presented = tool.result.get(key) if isinstance(tool.result, dict) else None
    return presented.get("id") if isinstance(presented, dict) else None


def _usage(row: models.LlmUsage) -> Dict[str, Any]:
    return {
        "purpose": row.purpose,
        "provider": row.provider,
        "model": row.model,
        **{name: getattr(row, name) or 0 for name in TOKENS},
        "request_count": row.iteration_count or 1,
        "estimated_cost_usd": row.estimated_cost_usd,
        # Each generate() call of the task, in order.
        "calls": row.calls,
    }


def _network(network: Optional[models.Network]) -> Dict[str, Any]:
    """The shown network and the uploaded one it was extracted from."""
    root = network
    while root is not None and root.parent_network is not None:
        root = root.parent_network
    return {
        "id": network.id if network else None,
        "name": network.name if network else None,
        "root_id": root.id if root else None,
        "root_name": root.name if root else None,
    }


def _tool(row: models.ToolExecution) -> Dict[str, Any]:
    return {
        "name": row.tool_name,
        "arguments": row.arguments,
        "status": row.status,
        "started_at": _iso(row.started_at),
        "duration_ms": _ms(row.started_at, row.completed_at),
        "error": row.error,
        "result": row.result,
        # What the model wrote before the calls of this step.
        "thought": row.thought,
    }


def _prompt_key(text: Optional[str]) -> Optional[str]:
    return hashlib.sha256(text.encode("utf-8")).hexdigest() if text else None


def _trace(row: Optional[models.AgentTurn]) -> Optional[Dict[str, Any]]:
    if row is None:
        return None
    return {
        "turn_id": row.id,
        "status": row.status,
        "provider": row.provider,
        "model": row.model,
        "started_at": _iso(row.started_at),
        "ended_at": _iso(row.ended_at),
        "system_prompt": _prompt_key(row.system_prompt),
        "events": row.events,
    }


def _agent_turns(db: Session, chat_id: int) -> List[models.AgentTurn]:
    return (
        db.query(models.AgentTurn)
        .options(undefer(models.AgentTurn.system_prompt))
        .filter_by(chat_id=chat_id)
        .order_by(models.AgentTurn.started_at)
        .all()
    )


def _answer_channel(
    message: models.ChatMessage,
    open_question: Optional[models.AnalysisInput],
    mode: str,
) -> Dict[str, Any]:
    """How this message answered the question the previous reply asked."""
    stored = _meta(message).get("answer_channel")
    if stored is not None:
        return {"answer_channel": stored, "answer_channel_inferred": False}
    # An open question is answered by the next message or retired by it
    # (ADR 0039), so an answered one was answered by this message.
    if open_question is None or open_question.status != "answered":
        return {"answer_channel": None, "answer_channel_inferred": False}
    if set(open_question.answer or {}) == {"free_text"}:
        channel = "typed_free"
    else:
        channel = "typed_number" if mode == "text" else UNKNOWN_CHANNEL
    return {"answer_channel": channel, "answer_channel_inferred": True}


def _reply_time(reply: Optional[models.ChatMessage], usage) -> tuple[Any, bool]:
    """When the reply was stored, and whether that is only a lower bound."""
    if reply is None:
        return None, False
    completed_at = _meta(reply).get("completed_at")
    if completed_at is not None:
        return as_utc(completed_at), False
    # `created_at` is when the storing transaction began, possibly before the
    # model wrote the reply. A failure report has a transaction of its own and
    # no usage.
    return reply.created_at, usage is not None


def _turns(
    db: Session, chat: models.Chat, traces: Dict[int, models.AgentTurn]
) -> List[Dict[str, Any]]:
    messages = (
        db.query(models.ChatMessage)
        .filter_by(chat_id=chat.id)
        .order_by(models.ChatMessage.id)
        .all()
    )
    questions = {
        row.id: row for row in db.query(models.AnalysisInput).filter_by(chat_id=chat.id)
    }
    turns: List[Dict[str, Any]] = []
    open_question = None
    for position, message in enumerate(messages):
        if message.role != "user":
            continue
        following = messages[position + 1 : position + 2]
        reply = following[0] if following and following[0].role != "user" else None
        executions = (
            sorted(reply.tool_executions, key=lambda row: row.id) if reply else []
        )
        usage = reply.usage if reply else None
        replied_at, lower_bound = _reply_time(reply, usage)
        asked = [
            question_id
            for row in executions
            if (question_id := _presented_id(row, "input_request"))
        ]
        turns.append(
            {
                "index": len(turns) + 1,
                "message_id": message.id,
                "reply_message_id": reply.id if reply else None,
                "user_message": message.content,
                # "webmcp" for a message a development agent sent (ADR 0076).
                "sent_via": _meta(message).get("sent_via"),
                "reply": reply.content if reply else None,
                "sent_at": _iso(message.created_at),
                "reply_time": _iso(replied_at),
                "reply_time_is_lower_bound": lower_bound,
                "elapsed_ms": _ms(message.created_at, replied_at),
                "app_version": _meta(reply).get("app_version") if reply else None,
                **_answer_channel(message, open_question, chat.presentation_mode),
                "questions_asked": asked,
                "tunings_offered": [
                    tuning_id
                    for row in executions
                    if (tuning_id := _presented_id(row, "parameter_tuning"))
                ],
                "tools": [_tool(row) for row in executions],
                "usage": _usage(usage) if usage else None,
                "trace": _trace(traces.get(reply.id)) if reply else None,
            }
        )
        open_question = questions.get(asked[-1]) if asked else None
    return turns


def _turn_at(turns: List[Dict[str, Any]], moment: datetime) -> Optional[int]:
    """The last turn begun by `moment`."""
    begun = [t["index"] for t in turns if as_utc(t["sent_at"]) <= as_utc(moment)]
    return begun[-1] if begun else None


def _tuning_changes(tunings, turns) -> List[Dict[str, Any]]:
    changes = [
        {
            "at": _iso(entry["at"]),
            "tuning_id": row.id,
            # Stored as "form" when the user applied it on the panel (ADR 0016).
            "source": "panel" if entry["source"] == "form" else "agent",
            "turn_index": _turn_at(turns, as_utc(entry["at"])),
            "sent_via": entry.get("via"),
            "changes": entry["changes"],
        }
        for row in tunings
        for entry in row.history or []
    ]
    return sorted(changes, key=lambda change: change["at"])


def chat_record(db: Session, chat_id: int) -> Dict[str, Any]:
    """Everything one chat did. The username is left out on purpose."""
    chat = db.get(models.Chat, chat_id)
    agent_turns = _agent_turns(db, chat_id)
    by_reply = {row.message_id: row for row in agent_turns if row.message_id}
    turns = _turns(db, chat, by_reply)
    questions = (
        db.query(models.AnalysisInput)
        .filter_by(chat_id=chat_id)
        .order_by(models.AnalysisInput.created_at)
        .all()
    )
    tunings = (
        db.query(models.ParameterTuning)
        .filter_by(chat_id=chat_id)
        .order_by(models.ParameterTuning.created_at)
        .all()
    )
    other_usage = (
        db.query(models.LlmUsage)
        .filter_by(chat_id=chat_id, message_id=None)
        .order_by(models.LlmUsage.id)
        .all()
    )
    app_versions: List[Dict[str, Any]] = []
    seen_versions = set()
    for turn in turns:
        version = turn.get("app_version")
        if version:
            key = (version.get("commit"), version.get("tag"), version.get("describe"))
            if key not in seen_versions:
                seen_versions.add(key)
                app_versions.append(version)
    return {
        "format_version": FORMAT_VERSION,
        "meaning": _MEANING,
        "chat_id": chat.id,
        "presentation_mode": chat.presentation_mode,
        "app_versions": app_versions,
        # What the chat is pinned to; null follows the user's default. Each
        # turn's usage names the model that ran.
        "provider": chat.provider,
        "model": chat.model,
        "network": _network(chat.network),
        "created_at": _iso(chat.created_at),
        "turns": turns,
        "questions": [
            {
                "id": row.id,
                "status": row.status,
                "specification": row.specification,
                "answer": row.answer,
            }
            for row in questions
        ],
        "tunings": [
            {
                "id": row.id,
                "status": row.status,
                "fields": row.specification.get("fields"),
                "initial_values": row.initial_values,
                "values": row.values,
                "confirmed_at": _iso(row.confirmed_at),
            }
            for row in tunings
        ],
        "tuning_changes": _tuning_changes(tunings, turns),
        "view_versions": view_versions.list_versions(db, chat_id),
        # Chat titles, and turns that spent tokens without storing a reply.
        "other_usage": [_usage(row) for row in other_usage],
        "turns_without_reply": [
            _trace(row) for row in agent_turns if row.message_id is None
        ],
        "system_prompts": {
            _prompt_key(row.system_prompt): row.system_prompt
            for row in agent_turns
            if row.system_prompt
        },
    }


# --- counts -------------------------------------------------------------------


def summarize(records: List[Dict[str, Any]]) -> Dict[str, Any]:
    """Counts over the chats of one row; `tools` maps a tool name to its calls."""
    turns = [turn for record in records for turn in record["turns"]]
    tools = [tool for turn in turns for tool in turn["tools"]]
    channels = Counter(t["answer_channel"] for t in turns if t["answer_channel"])
    sources = Counter(
        change["source"] for record in records for change in record["tuning_changes"]
    )
    usages = [turn["usage"] for turn in turns if turn["usage"]] + [
        usage
        for record in records
        for usage in record["other_usage"]
        if usage["purpose"] != PURPOSE_TITLE
    ]
    return {
        "user_turns": len(turns),
        # Sent or applied by a development agent; nonzero means a test (ADR 0076).
        "webmcp_turns": sum(turn["sent_via"] == "webmcp" for turn in turns),
        "webmcp_tuning_changes": sum(
            change["sent_via"] == "webmcp"
            for record in records
            for change in record["tuning_changes"]
        ),
        "tool_calls": len(tools),
        "tools_failed": sum(tool["status"] == "failed" for tool in tools),
        # Refused once so the model could load the tool first; not an error.
        "tools_deferred": sum(tool["status"] == "deferred" for tool in tools),
        "questions_shown": sum(len(record["questions"]) for record in records),
        **{f"answers_{name}": channels[name] for name in CHANNELS},
        "answers_channel_unknown": channels[UNKNOWN_CHANNEL],
        "tunings_offered": sum(len(record["tunings"]) for record in records),
        "tuning_changes_panel": sources["panel"],
        "tuning_changes_agent": sources["agent"],
        "llm_wait_ms": sum(turn["elapsed_ms"] or 0 for turn in turns),
        "llm_wait_is_lower_bound": any(t["reply_time_is_lower_bound"] for t in turns),
        "turns_without_reply": sum(turn["reply_time"] is None for turn in turns),
        **{name: sum(usage[name] for usage in usages) for name in TOKENS},
        "tools": Counter(tool["name"] for tool in tools),
    }
