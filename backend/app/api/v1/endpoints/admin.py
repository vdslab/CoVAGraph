"""Administrator chat review, model policy and spending (ADR 0075, 0083, 0093)."""

import asyncio
from datetime import timezone
from typing import Literal, Optional

from fastapi import APIRouter, Depends, HTTPException, status
from fastapi.responses import JSONResponse, Response
from pydantic import AwareDatetime, BaseModel
from sqlalchemy import func
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app import schemas
from app.api.v1.endpoints.auth import get_current_user
from app.core import admin, database, security
from app.schemas.usage import AdminUsageReport, UsageTagInput
from app.services import (
    admin_view,
    study_export,
    usage_report,
    user_settings,
    view_versions,
)
from app.services.llm import model_admin
from app.services.llm import usage as llm_usage
from app.services.llm.catalog import get_available_provider_catalog, read_policy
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
    user_id: Optional[int] = None,
    _: models.User = Depends(get_admin_user),
    db: Session = Depends(database.get_db),
):
    """Every user's chats, or one user's, most recently active first."""
    return admin_view.list_chats(db, user_id=user_id)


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


@router.get("/chats/{chat_id}/view-versions/{number}/thumbnail")
def read_chat_view_version_thumbnail(
    chat_id: int,
    number: int,
    _: models.User = Depends(get_admin_user),
    db: Session = Depends(database.get_db),
):
    """Thinned thumbnail and metadata for any saved view version of a chat."""
    if db.get(models.Chat, chat_id) is None:
        raise HTTPException(status_code=404, detail="Chat not found")
    version = view_versions.get(db, chat_id, number)
    if version is None:
        raise HTTPException(status_code=404, detail="View version not found")
    return {**view_versions.describe(db, version), "thumbnail": version.thumbnail}


@router.get("/chats/{chat_id}/view-versions/{number}/image")
def read_chat_view_version_image(
    chat_id: int,
    number: int,
    _: models.User = Depends(get_admin_user),
    db: Session = Depends(database.get_db),
):
    """Rendered canvas image for any saved view version of a chat."""
    if db.get(models.Chat, chat_id) is None:
        raise HTTPException(status_code=404, detail="Chat not found")
    version = view_versions.get(db, chat_id, number)
    if version is None or version.image_type is None:
        raise HTTPException(status_code=404, detail="This version has no picture")
    return Response(
        content=version.image,
        media_type=version.image_type,
        headers={"Cache-Control": "private, max-age=31536000, immutable"},
    )


def _user_row(user: models.User, chat_count: int) -> dict:
    return {
        "id": user.id,
        "username": user.username,
        "is_admin": admin.is_admin(user.username),
        "language": user.language,
        "default_provider": user.default_provider,
        "default_model": user.default_model,
        "chat_count": chat_count,
    }


@router.get("/users")
def list_users(
    _: models.User = Depends(get_admin_user),
    db: Session = Depends(database.get_db),
):
    """List every registered user with role, language and chat count."""
    chat_counts = (
        db.query(
            models.Chat.user_id,
            func.count(models.Chat.id).label("chat_count"),
        )
        .group_by(models.Chat.user_id)
        .subquery()
    )
    rows = (
        db.query(models.User, chat_counts.c.chat_count)
        .outerjoin(chat_counts, chat_counts.c.user_id == models.User.id)
        .order_by(models.User.id.desc())
        .all()
    )
    return [_user_row(user, int(chat_count or 0)) for user, chat_count in rows]


@router.get("/users/{user_id}")
def read_user(
    user_id: int,
    _: models.User = Depends(get_admin_user),
    db: Session = Depends(database.get_db),
):
    user = db.get(models.User, user_id)
    if user is None:
        raise HTTPException(status_code=404, detail="User not found")
    return _user_row(user, db.query(models.Chat).filter_by(user_id=user_id).count())


@router.post("/users", status_code=status.HTTP_201_CREATED)
def create_user(
    body: schemas.UserCreate,
    _: models.User = Depends(get_admin_user),
    db: Session = Depends(database.get_db),
):
    """Register a user regardless of ALLOW_REGISTRATION (no auth cookie issued)."""
    existing = (
        db.query(models.User).filter(models.User.username == body.username).first()
    )
    if existing:
        raise HTTPException(status_code=409, detail="Username already registered")
    db_user = models.User(
        username=body.username,
        hashed_password=security.get_password_hash(body.password),
        language=body.language,
    )
    db.add(db_user)
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(
            status_code=409, detail="Username already registered"
        ) from exc
    db.refresh(db_user)
    return _user_row(db_user, 0)


@router.patch("/users/{user_id}")
def update_user(
    user_id: int,
    body: schemas.UserSettingsUpdate,
    _: models.User = Depends(get_admin_user),
    db: Session = Depends(database.get_db),
):
    """Change an account's screen language or default model (ADR 0085, 0093)."""
    user = db.get(models.User, user_id)
    if user is None:
        raise HTTPException(status_code=404, detail="User not found")
    user_settings.apply(db, user, body)
    db.commit()
    return _user_row(user, db.query(models.Chat).filter_by(user_id=user_id).count())


@router.get("/usage", response_model=AdminUsageReport)
def read_usage(
    since: Optional[AwareDatetime] = None,
    until: Optional[AwareDatetime] = None,
    tz: Optional[str] = None,
    user_id: Optional[int] = None,
    _: models.User = Depends(get_admin_user),
    db: Session = Depends(database.get_db),
):
    """Usage of everyone, or of one user, from `since` up to, not including, `until`.

    `tags` always covers the whole record, whatever the period.
    """
    since = since and since.astimezone(timezone.utc)
    until = until and until.astimezone(timezone.utc)
    report = usage_report.all_usage(db, since, until, tz, user_id)
    return {**report, "tags": usage_report.tag_usage(db, user_id)}


def _save_tag(db: Session, tag: models.UsageTag, body: UsageTagInput) -> dict:
    tag.name = body.name
    tag.starts_at = body.starts_at.astimezone(timezone.utc)
    db.add(tag)
    db.commit()
    return {"id": tag.id}


def _get_tag(db: Session, tag_id: int) -> models.UsageTag:
    tag = db.get(models.UsageTag, tag_id)
    if tag is None:
        raise HTTPException(status_code=404, detail="Tag not found")
    return tag


@router.post("/usage/tags", status_code=status.HTTP_201_CREATED)
def create_usage_tag(
    body: UsageTagInput,
    _: models.User = Depends(get_admin_user),
    db: Session = Depends(database.get_db),
):
    return _save_tag(db, models.UsageTag(), body)


@router.put("/usage/tags/{tag_id}")
def update_usage_tag(
    tag_id: int,
    body: UsageTagInput,
    _: models.User = Depends(get_admin_user),
    db: Session = Depends(database.get_db),
):
    return _save_tag(db, _get_tag(db, tag_id), body)


@router.delete("/usage/tags/{tag_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_usage_tag(
    tag_id: int,
    _: models.User = Depends(get_admin_user),
    db: Session = Depends(database.get_db),
):
    """Remove the tag only; the usage it marked stays."""
    db.delete(_get_tag(db, tag_id))
    db.commit()


class PolicyUpdate(BaseModel):
    allowed: list[tuple[str, str]]
    default: tuple[str, str]


@router.get("/models")
def model_settings(
    _: models.User = Depends(get_admin_user),
    db: Session = Depends(database.get_db),
):
    policy = read_policy(db)
    return {
        "source": "database" if policy else "environment",
        "providers": get_available_provider_catalog(policy, include_disabled=True),
    }


def _candidates():
    return {
        (p["id"], m["id"])
        for p in get_available_provider_catalog(include_disabled=True)
        for m in p["models"]
    }


@router.put("/models")
def save_models(
    body: PolicyUpdate,
    _: models.User = Depends(get_admin_user),
    db: Session = Depends(database.get_db),
):
    allowed = set(body.allowed)
    if body.default not in allowed or not allowed <= _candidates():
        raise HTTPException(422, "Choose supported models and an enabled default.")
    provider, model = body.default
    db.merge(
        models.ModelPolicy(
            id=1, allowed=sorted(allowed), provider=provider, model=model
        )
    )
    db.commit()
    return {"saved": True}


class ModelRequest(BaseModel):
    provider: str
    model: str


@router.post("/models/{action}")
async def diagnose_model(
    action: Literal["discover", "test"],
    body: ModelRequest,
    current_user: models.User = Depends(get_admin_user),
    db: Session = Depends(database.get_db),
):
    user_id = current_user.id
    database.end_transaction(db)  # the provider may take seconds
    if (body.provider, body.model) not in await asyncio.to_thread(_candidates):
        raise HTTPException(422, "Unsupported model")
    try:
        async with asyncio.timeout(30):
            if action == "discover":
                return await model_admin.discover(body.provider, body.model)
            used = await model_admin.probe(body.provider, body.model)
    except PermissionError as exc:
        raise HTTPException(
            403, "Catalog access denied. Check Vertex AI serviceusage.services.use."
        ) from exc
    except Exception as exc:
        raise HTTPException(
            502, "Provider request failed. Check credentials and model access."
        ) from exc
    llm_usage.record_usage(
        db,
        used,
        provider=body.provider,
        model=body.model,
        user_id=user_id,
        purpose=llm_usage.PURPOSE_MODEL_TEST,
    )
    db.commit()
    return {"ok": True}
