"""Build/runtime Git version metadata (commit SHA, tag, describe)."""

from functools import lru_cache
import os
from pathlib import Path
import subprocess
from typing import Dict, Optional


def _clean(value: Optional[str]) -> Optional[str]:
    text = (value or "").strip()
    return text or None


def _find_git_root() -> Optional[Path]:
    here = Path(__file__).resolve()
    for parent in (here, *here.parents):
        if (parent / ".git").exists():
            return parent
    return None


def _git(repo_root: Path, *args: str) -> Optional[str]:
    try:
        completed = subprocess.run(
            ["git", *args],
            cwd=repo_root,
            capture_output=True,
            text=True,
            timeout=2,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    if completed.returncode != 0:
        return None
    return _clean(completed.stdout)


@lru_cache(maxsize=1)
def current() -> Optional[Dict[str, Optional[str]]]:
    """Return ``{"commit", "tag", "describe"}`` or ``None`` if unavailable."""
    commit = _clean(os.getenv("APP_GIT_COMMIT"))
    tag = _clean(os.getenv("APP_GIT_TAG"))
    describe = _clean(os.getenv("APP_GIT_DESCRIBE"))

    if commit is None:
        root = _find_git_root()
        if root is not None:
            commit = _git(root, "rev-parse", "--short", "HEAD")
            if tag is None:
                tags = _git(root, "tag", "--points-at", "HEAD")
                tag = tags.splitlines()[0].strip() if tags else None
            if describe is None:
                describe = _git(root, "describe", "--tags", "--always")

    if commit is None and tag is None and describe is None:
        return None
    return {"commit": commit, "tag": tag, "describe": describe}


def clear_cache() -> None:
    """Clear the cached version metadata (used by tests)."""
    current.cache_clear()
