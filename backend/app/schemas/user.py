"""Accounts, sign-in tokens and per-user settings."""

from typing import Optional

from pydantic import BaseModel, ConfigDict, Field, computed_field

from app.core import admin


class UserBase(BaseModel):
    username: str


class UserCreate(UserBase):
    username: str = Field(min_length=1, max_length=50, pattern=r"^[A-Za-z0-9._-]+$")
    password: str = Field(min_length=8, max_length=128)


class User(UserBase):
    id: int

    model_config = ConfigDict(from_attributes=True)

    @computed_field  # type: ignore[prop-decorator]
    @property
    def is_admin(self) -> bool:
        """May read every chat at /admin (ADR 0075)."""
        return admin.is_admin(self.username)


class Token(BaseModel):
    access_token: str
    token_type: str


class PasswordChange(BaseModel):
    current_password: str = Field(min_length=1, max_length=128)
    new_password: str = Field(min_length=8, max_length=128)


class UserSettings(BaseModel):
    username: str
    default_provider: Optional[str] = None
    default_model: Optional[str] = None


class UserSettingsUpdate(BaseModel):
    """Both set to pin a default, both null to fall back to the server default."""

    default_provider: Optional[str] = None
    default_model: Optional[str] = None
