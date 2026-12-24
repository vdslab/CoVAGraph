"""What an administrator reads: every chat, and one chat's record (ADR 0075).

Read only. A chat's record is the study export's (ADR 0072), with the owner's
name, which the export leaves out.
"""

from typing import Any, Dict, List, Optional

from sqlalchemy import func
from sqlalchemy.orm import Session

from app.services import study_export, usage_report
from common import models

CHAT_LIMIT = 500


def list_chats(
    db: Session, limit: int = CHAT_LIMIT, user_id: Optional[int] = None
) -> List[Dict[str, Any]]:
    """The most recently active chats, of everyone or one user, with their counts."""
    turns = (
        db.query(
            models.ChatMessage.chat_id,
            func.count(models.ChatMessage.id).label("turns"),
            func.max(models.ChatMessage.created_at).label("last_message_at"),
        )
        .filter(models.ChatMessage.role == "user")
        .group_by(models.ChatMessage.chat_id)
        .subquery()
    )
    usage = (
        db.query(
            models.LlmUsage.chat_id,
            func.coalesce(func.sum(models.LlmUsage.input_tokens), 0).label("input"),
            func.coalesce(func.sum(models.LlmUsage.output_tokens), 0).label("output"),
            func.sum(models.LlmUsage.estimated_cost_usd).label("cost"),
        )
        .group_by(models.LlmUsage.chat_id)
        .subquery()
    )
    tools = (
        db.query(
            models.ChatMessage.chat_id,
            func.count(models.ToolExecution.id).label("tool_calls"),
        )
        .join(
            models.ToolExecution,
            models.ToolExecution.message_id == models.ChatMessage.id,
        )
        .group_by(models.ChatMessage.chat_id)
        .subquery()
    )
    last = func.coalesce(turns.c.last_message_at, models.Chat.created_at)
    chat = models.Chat
    # Columns, not the entity: a chat's visualization_state is large.
    query = (
        db.query(
            chat.id,
            chat.name,
            chat.presentation_mode,
            chat.provider,
            chat.model,
            chat.created_at,
            models.User.id.label("user_id"),
            models.User.username,
            models.Network.name.label("network_name"),
            turns.c.turns,
            last.label("last_active_at"),
            usage.c.input,
            usage.c.output,
            usage.c.cost,
            tools.c.tool_calls,
        )
        .join(models.User, models.User.id == models.Chat.user_id)
        .outerjoin(models.Network, models.Network.id == models.Chat.network_id)
        .outerjoin(turns, turns.c.chat_id == models.Chat.id)
        .outerjoin(usage, usage.c.chat_id == models.Chat.id)
        .outerjoin(tools, tools.c.chat_id == models.Chat.id)
    )
    if user_id is not None:
        query = query.filter(chat.user_id == user_id)
    rows = query.order_by(last.desc(), chat.id.desc()).limit(limit).all()
    return [
        {
            "id": chat_id,
            "name": name,
            "user_id": owner_id,
            "username": username,
            "presentation_mode": mode,
            "network": network_name,
            "provider": provider,
            "model": model,
            "created_at": study_export._iso(created_at),
            "last_active_at": study_export._iso(last_active_at),
            "turns": turn_count or 0,
            "tool_calls": tool_calls or 0,
            "input_tokens": int(input_tokens or 0),
            "output_tokens": int(output_tokens or 0),
            "estimated_cost_usd": cost,
        }
        for (
            chat_id,
            name,
            mode,
            provider,
            model,
            created_at,
            owner_id,
            username,
            network_name,
            turn_count,
            last_active_at,
            input_tokens,
            output_tokens,
            cost,
            tool_calls,
        ) in rows
    ]


def chat_detail(db: Session, chat_id: int) -> Dict[str, Any] | None:
    chat = db.get(models.Chat, chat_id)
    if chat is None:
        return None
    return {
        "chat": {"id": chat.id, "name": chat.name, "username": chat.user.username},
        "usage": usage_report.chat_usage(db, chat_id)["totals"],
        "record": study_export.chat_record(db, chat_id),
    }
