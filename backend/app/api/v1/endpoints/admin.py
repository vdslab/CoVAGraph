"""Read-only access to every chat for administrators (ADR 0075)."""

from fastapi import APIRouter, Depends, HTTPException, status
from fastapi.responses import JSONResponse
from sqlalchemy.orm import Session

from app.api.v1.endpoints.auth import get_current_user
from app.core import admin, database
from app.services import admin_view, study_export
from common import models

router = APIRouter(prefix="/admin", tags=["admin"])


def get_admin_user(
    current_user: models.User = Depends(get_current_user),
) -> models.User:
    """The current user, if ADMIN_USERNAMES names them; otherwise 403."""
    if not admin.is_admin(current_user.username):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN, detail="Not an admin"
        )
    return current_user


@router.get("/chats")
def list_chats(
    _: models.User = Depends(get_admin_user),
    db: Session = Depends(database.get_db),
):
    """Every user's chats, most recently active first, with their counts."""
    return admin_view.list_chats(db)


@router.get("/chats/{chat_id}")
def read_chat(
    chat_id: int,
    _: models.User = Depends(get_admin_user),
    db: Session = Depends(database.get_db),
):
    """One chat's record turn by turn: messages, tools, tokens and the trace."""
    detail = admin_view.chat_detail(db, chat_id)
    if detail is None:
        raise HTTPException(status_code=404, detail="Chat not found")
    return detail


@router.get("/chats/{chat_id}/export")
def export_chat(
    chat_id: int,
    _: models.User = Depends(get_admin_user),
    db: Session = Depends(database.get_db),
):
    """The chat's record as `python -m app.study_export` writes it (ADR 0072)."""
    if db.get(models.Chat, chat_id) is None:
        raise HTTPException(status_code=404, detail="Chat not found")
    return JSONResponse(
        study_export.chat_record(db, chat_id),
        headers={"Content-Disposition": f'attachment; filename="chat-{chat_id}.json"'},
    )
