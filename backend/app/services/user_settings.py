"""Changing an account's settings, by its owner or an administrator (ADR 0093)."""

from fastapi import HTTPException
from sqlalchemy.orm import Session

from app import schemas
from app.services.llm.catalog import get_available_provider_catalog, read_policy
from common import models


def apply(db: Session, user: models.User, body: schemas.UserSettingsUpdate) -> None:
    """Set the fields `body` names on `user`; the caller commits."""
    if "language" in body.model_fields_set:
        user.language = body.language
    if body.model_fields_set & {"default_provider", "default_model"}:
        _set_default_model(db, user, body)


def _set_default_model(
    db: Session, user: models.User, body: schemas.UserSettingsUpdate
) -> None:
    provider, model = body.default_provider, body.default_model
    if (provider is None) != (model is None):
        raise HTTPException(
            status_code=422, detail="Set both provider and model, or neither"
        )
    if provider is not None:
        offered = {
            (p["id"], m["id"])
            for p in get_available_provider_catalog(read_policy(db))
            for m in p["models"]
        }
        if (provider, model) not in offered:
            raise HTTPException(
                status_code=422, detail=f"Unavailable model: {provider}/{model}"
            )

    user.default_provider = provider
    user.default_model = model
