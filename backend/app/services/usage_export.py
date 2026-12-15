"""Detailed LLM usage for download: per task, per call, with what it did (ADR 0065).

Built only from the database, so the same export gives the same answer
whenever it is taken. `FORMAT_VERSION` goes up when a key changes meaning
or is removed; evaluation scripts read these files.
"""

from collections import defaultdict
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from sqlalchemy import or_
from sqlalchemy.orm import Session

from app.services import usage_report
from app.services.llm.pricing import estimate_cost_usd
from app.services.llm.providers.types import UsageData
from common import models

FORMAT_VERSION = 1

_COUNTS = (
    "input_tokens",
    "output_tokens",
    "cached_input_tokens",
    "cache_write_tokens",
    "reasoning_tokens",
)


def _iso(value: Optional[datetime]) -> Optional[str]:
    return value.isoformat() if value else None


def _duration_ms(start: Optional[datetime], end: Optional[datetime]) -> Optional[int]:
    if start is None or end is None:
        return None
    return int((end - start).total_seconds() * 1000)


def _calls(row: models.LlmUsage) -> List[Dict[str, Any]]:
    """Each generate() call of the task, with its own estimated cost."""
    on = row.created_at.date() if row.created_at else None
    out = []
    for index, call in enumerate(row.calls or [], start=1):
        counts = {name: int(call.get(name) or 0) for name in _COUNTS}
        out.append(
            {
                "index": index,
                **counts,
                "estimated_cost_usd": estimate_cost_usd(
                    row.model, UsageData(**counts), row.provider, on
                ),
            }
        )
    return out


def _tools(db: Session, message_ids: List[int]) -> Dict[int, List[Dict[str, Any]]]:
    by_message: Dict[int, List[Dict[str, Any]]] = defaultdict(list)
    if not message_ids:
        return by_message
    rows = (
        db.query(models.ToolExecution)
        .filter(models.ToolExecution.message_id.in_(message_ids))
        .order_by(models.ToolExecution.id)
        .all()
    )
    for row in rows:
        by_message[row.message_id].append(
            {
                "name": row.tool_name,
                "status": row.status,
                "duration_ms": _duration_ms(row.started_at, row.completed_at),
                "error": row.error,
            }
        )
    return by_message


def _requests(db: Session, replies: List[models.ChatMessage]) -> Dict[int, str]:
    """The user message each reply answered: the last one before it."""
    out: Dict[int, str] = {}
    for reply in replies:
        request = (
            db.query(models.ChatMessage.content)
            .filter(
                models.ChatMessage.chat_id == reply.chat_id,
                models.ChatMessage.role == "user",
                models.ChatMessage.id < reply.id,
            )
            .order_by(models.ChatMessage.id.desc())
            .first()
        )
        if request is not None:
            out[reply.id] = request[0]
    return out


def export(db: Session, user_id: int, chat_id: Optional[int] = None) -> Dict[str, Any]:
    """Every usage entry of the user (or of one of their chats), oldest first."""
    query = db.query(models.LlmUsage)
    if chat_id is not None:
        query = query.filter(models.LlmUsage.chat_id == chat_id)
    else:
        own_chats = db.query(models.Chat.id).filter(models.Chat.user_id == user_id)
        query = query.filter(
            or_(
                models.LlmUsage.user_id == user_id,
                models.LlmUsage.chat_id.in_(own_chats),
            )
        )
    rows = query.order_by(
        models.LlmUsage.created_at.asc(), models.LlmUsage.id.asc()
    ).all()

    message_ids = [row.message_id for row in rows if row.message_id is not None]
    replies = (
        db.query(models.ChatMessage)
        .filter(models.ChatMessage.id.in_(message_ids))
        .all()
        if message_ids
        else []
    )
    requests = _requests(db, replies)
    tools = _tools(db, message_ids)
    chat_ids = {row.chat_id for row in rows if row.chat_id is not None}
    chat_rows = (
        db.query(models.Chat.id, models.Chat.name, models.Chat.presentation_mode)
        .filter(models.Chat.id.in_(chat_ids))
        .all()
        if chat_ids
        else []
    )
    chat_names = {row.id: row.name for row in chat_rows}
    chat_modes = {row.id: row.presentation_mode for row in chat_rows}

    by_model: Dict[str, List[models.LlmUsage]] = defaultdict(list)
    entries = []
    for row in rows:
        by_model[f"{row.provider}/{row.model}"].append(row)
        entries.append(
            {
                "id": row.id,
                "created_at": _iso(row.created_at),
                "chat_id": row.chat_id,
                "chat_name": chat_names.get(row.chat_id),
                "presentation_mode": chat_modes.get(row.chat_id),
                "message_id": row.message_id,
                "purpose": row.purpose,
                "provider": row.provider,
                "model": row.model,
                **{name: getattr(row, name) or 0 for name in _COUNTS},
                "uncached_input_tokens": max(
                    (row.input_tokens or 0)
                    - (row.cached_input_tokens or 0)
                    - (row.cache_write_tokens or 0),
                    0,
                ),
                "request_count": row.iteration_count or 1,
                "estimated_cost_usd": row.estimated_cost_usd,
                "request": requests.get(row.message_id),
                "calls": _calls(row),
                "tools": tools.get(row.message_id, []),
            }
        )

    return {
        "format_version": FORMAT_VERSION,
        "exported_at": datetime.now(timezone.utc).isoformat(),
        "scope": {"chat_id": chat_id} if chat_id is not None else {"user": "all chats"},
        "meaning": (
            "input_tokens include cache reads and writes; output_tokens include "
            "reasoning (ADR 0025). Costs are estimates in USD; null means unpriced."
        ),
        "totals": usage_report.summarize(rows),
        "by_model": {
            name: usage_report.summarize(group) for name, group in by_model.items()
        },
        "entries": entries,
    }
