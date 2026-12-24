from datetime import datetime, timedelta, timezone
from typing import Optional

from fastapi import APIRouter, Depends, Query
from fastapi.responses import JSONResponse
from sqlalchemy.orm import Session

from app import schemas
from app.api.v1.endpoints.auth import get_current_user
from app.core import database
from app.services import usage_export, usage_report, user_settings
from common import models

router = APIRouter(prefix="/users", tags=["users"])


def _settings(user: models.User) -> dict:
    return {
        "username": user.username,
        "default_provider": user.default_provider,
        "default_model": user.default_model,
        "language": user.language,
    }


@router.get("/me/settings", response_model=schemas.UserSettings)
def read_settings(current_user: models.User = Depends(get_current_user)):
    """The current user's settings."""
    return _settings(current_user)


@router.patch("/me/settings", response_model=schemas.UserSettings)
def update_settings(
    body: schemas.UserSettingsUpdate,
    current_user: models.User = Depends(get_current_user),
    db: Session = Depends(database.get_db),
):
    """Set the screen language, and the model of chats that have not pinned one.

    The provider and model must be a pair `GET /chat/providers` currently
    offers; send both as null to fall back to the server default.
    """
    user_settings.apply(db, current_user, body)
    db.commit()
    db.refresh(current_user)
    return _settings(current_user)


@router.get("/me/usage", response_model=schemas.UserUsageReport)
def read_usage(
    days: Optional[int] = Query(
        30, ge=1, le=3650, description="Look back this many days; omit for 30."
    ),
    all_time: bool = Query(False, description="Ignore `days` and include everything."),
    tz: Optional[str] = Query(None, description="IANA time zone for daily totals."),
    current_user: models.User = Depends(get_current_user),
    db: Session = Depends(database.get_db),
):
    """The current user's LLM usage: totals, and per model, chat and day."""
    since = None if all_time else datetime.now(timezone.utc) - timedelta(days=days)
    return usage_report.user_usage(db, current_user.id, since=since, tz=tz)


@router.get("/me/usage/export")
def export_usage(
    current_user: models.User = Depends(get_current_user),
    db: Session = Depends(database.get_db),
):
    """Download usage for all of the current user's chats as JSON (ADR 0065)."""
    return JSONResponse(
        usage_export.export(db, current_user.id),
        headers={"Content-Disposition": 'attachment; filename="usage-all.json"'},
    )
