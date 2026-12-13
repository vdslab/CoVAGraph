"""The migration history stays one line, and startup migration is opt-in (ADR 0066)."""

from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import pytest
from alembic.config import Config
from alembic.script import ScriptDirectory

from app.core import migrations

BACKEND = Path(__file__).resolve().parents[1]


def test_alembic_has_a_single_head():
    """Two heads make `alembic upgrade head` fail, and the app would not start."""
    script = ScriptDirectory.from_config(Config(str(BACKEND / "alembic.ini")))
    assert len(script.get_heads()) == 1, script.get_heads()


def test_startup_migration_is_off_unless_asked(monkeypatch):
    monkeypatch.delenv(migrations.ENABLED_ENV, raising=False)
    assert not migrations.enabled()
    monkeypatch.setenv(migrations.ENABLED_ENV, "1")
    assert migrations.enabled()


def test_failed_upgrade_stops_startup():
    failed = SimpleNamespace(returncode=1, stderr="boom")
    with patch.object(migrations.subprocess, "run", return_value=failed):
        with pytest.raises(RuntimeError):
            migrations.upgrade_to_head()
