"""Storing each agent turn's trace with its reply (ADR 0075)."""

from datetime import datetime, timezone
from typing import Optional

from sqlalchemy.orm import Session

from app.core.logging import get_logger
from app.services.llm.trace import TurnTrace
from common import models

logger = get_logger(__name__)


def turn_status(trace: TurnTrace, message_id: Optional[int]) -> str:
    """`failed` when the turn ended in an error, `empty` when nothing was stored."""
    ended = [event for event in trace.events if event.get("event") == "turn_end"]
    if any(event.get("error") for event in ended) or not ended:
        return "failed"
    return "completed" if message_id is not None else "empty"


def store(db: Session, trace: TurnTrace, message_id: Optional[int]) -> None:
    """Add the turn's row and commit. Never raises: the trace only observes.

    Call after the reply is committed, so a failure here loses only this row.
    A turn that failed before the agent started has no events and no row.
    """
    if not trace.events or trace.chat_id is None:
        return
    try:
        db.add(
            models.AgentTurn(
                id=trace.turn_id,
                chat_id=trace.chat_id,
                message_id=message_id,
                status=turn_status(trace, message_id),
                provider=trace.provider,
                model=trace.model,
                system_prompt=trace.system_prompt,
                events=trace.events,
                started_at=trace.started_at,
                ended_at=datetime.now(timezone.utc),
            )
        )
        db.commit()
    except Exception:
        logger.exception(f"Failed to store turn {trace.turn_id}")
        db.rollback()
