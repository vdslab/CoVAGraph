"""Bring the database schema up to date when the app starts (ADR 0066).

Under `uvicorn --reload` only the worker restarts on a code change, so a
command that ran `alembic upgrade head` before uvicorn would not see a new
revision. Running it from the app's startup applies a new migration on the
reload that saving it causes. Alembic runs in a subprocess: its env.py
calls `logging.config.fileConfig`, which would silence the app's loggers.
"""

import os
import subprocess
import sys
from pathlib import Path

from app.core.logging import get_logger

logger = get_logger(__name__)

BACKEND_DIR = Path(__file__).resolve().parents[2]
ENABLED_ENV = "MIGRATE_ON_STARTUP"


def enabled() -> bool:
    return os.getenv(ENABLED_ENV, "").strip().lower() in {"1", "true", "yes"}


def upgrade_to_head() -> None:
    """Run `alembic upgrade head`; raise so the app does not start on failure."""
    result = subprocess.run(
        [sys.executable, "-m", "alembic", "upgrade", "head"],
        cwd=BACKEND_DIR,
        capture_output=True,
        text=True,
    )
    applied = [
        line.split("Running upgrade", 1)[1].strip()
        for line in result.stderr.splitlines()
        if "Running upgrade" in line
    ]
    if result.returncode != 0:
        logger.error(f"Database migration failed:\n{result.stderr.strip()}")
        raise RuntimeError("alembic upgrade head failed; the app will not start")
    if applied:
        for step in applied:
            logger.info(f"Applied migration {step}")
    else:
        logger.info("Database schema is up to date")
