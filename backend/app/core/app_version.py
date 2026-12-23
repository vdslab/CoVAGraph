"""Build/runtime Git version metadata (commit SHA, tag, describe)."""

from functools import lru_cache
import json
import os
from pathlib import Path
import subprocess
from typing import Dict, Optional

_BAKED_PATH = Path(__file__).resolve().parents[2] / ".app_version.json"
_ARCHIVE_INFO_PATH = Path(__file__).resolve().with_name("_git_archive_info.txt")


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


def _read_packed_refs(git_dir: Path) -> tuple[Dict[str, str], Dict[str, str]]:
    """Return ``(refs_by_name, tags_by_commit)`` from ``packed-refs``."""
    refs: Dict[str, str] = {}
    tags_by_commit: Dict[str, str] = {}
    packed = git_dir / "packed-refs"
    if not packed.is_file():
        return refs, tags_by_commit
    last_tag_name: Optional[str] = None
    try:
        lines = packed.read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return refs, tags_by_commit
    for raw in lines:
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("^") and last_tag_name:
            peeled_sha = line[1:].strip()
            tags_by_commit.setdefault(peeled_sha, last_tag_name)
            last_tag_name = None
            continue
        parts = line.split(maxsplit=1)
        if len(parts) != 2:
            last_tag_name = None
            continue
        sha, ref_name = parts
        refs[ref_name] = sha
        if ref_name.startswith("refs/tags/"):
            last_tag_name = ref_name[len("refs/tags/") :]
            tags_by_commit.setdefault(sha, last_tag_name)
        else:
            last_tag_name = None
    return refs, tags_by_commit


def _read_git_dir(git_dir: Path) -> Optional[Dict[str, Optional[str]]]:
    """Read commit SHA and exact tag directly from a ``.git`` directory."""
    if not git_dir.is_dir():
        return None
    head_file = git_dir / "HEAD"
    if not head_file.is_file():
        return None
    try:
        head = head_file.read_text(encoding="utf-8", errors="replace").strip()
    except OSError:
        return None
    if not head:
        return None

    packed_refs, packed_tags = _read_packed_refs(git_dir)
    full_sha: Optional[str] = None
    if head.startswith("ref:"):
        ref_name = head[len("ref:") :].strip()
        ref_path = git_dir / ref_name
        if ref_path.is_file():
            try:
                full_sha = _clean(ref_path.read_text(encoding="utf-8", errors="replace"))
            except OSError:
                full_sha = None
        if full_sha is None:
            full_sha = packed_refs.get(ref_name)
    else:
        full_sha = head

    if not full_sha:
        return None

    short_sha = full_sha[:7]
    exact_tag: Optional[str] = None

    tags_dir = git_dir / "refs" / "tags"
    if tags_dir.is_dir():
        for tag_file in sorted(tags_dir.rglob("*")):
            if not tag_file.is_file():
                continue
            try:
                tag_sha = _clean(tag_file.read_text(encoding="utf-8", errors="replace"))
            except OSError:
                continue
            if tag_sha == full_sha:
                exact_tag = str(tag_file.relative_to(tags_dir))
                break

    if exact_tag is None:
        exact_tag = packed_tags.get(full_sha)

    return {
        "commit": short_sha,
        "tag": exact_tag,
        "describe": exact_tag or short_sha,
    }


def _read_baked_file(path: Optional[Path] = None) -> Optional[Dict[str, Optional[str]]]:
    target = _BAKED_PATH if path is None else path
    if not target.is_file():
        return None
    try:
        data = json.loads(target.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError, TypeError):
        return None
    if not isinstance(data, dict):
        return None
    commit = _clean(data.get("commit"))
    tag = _clean(data.get("tag"))
    describe = _clean(data.get("describe"))
    if commit is None and tag is None and describe is None:
        return None
    return {"commit": commit, "tag": tag, "describe": describe}


def _read_archive_info(
    path: Optional[Path] = None,
) -> Optional[Dict[str, Optional[str]]]:
    """Read version metadata expanded by ``git archive`` (``export-subst``)."""
    target = _ARCHIVE_INFO_PATH if path is None else path
    if not target.is_file():
        return None
    try:
        lines = target.read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return None
    values: Dict[str, str] = {}
    for line in lines:
        if "=" not in line:
            continue
        key, raw = line.split("=", 1)
        val = raw.strip()
        if not val or "$Format:" in val or "%(" in val:
            continue
        values[key.strip()] = val

    commit = _clean(values.get("commit"))
    if not commit:
        return None

    tag: Optional[str] = None
    decorations = values.get("decorations", "")
    for item in decorations.split(","):
        item = item.strip()
        if item.startswith("tag:"):
            tag = _clean(item[len("tag:") :])
            if tag:
                break

    describe = _clean(values.get("describe")) or tag or commit
    return {"commit": commit, "tag": tag, "describe": describe}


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
            if commit is None:
                parsed = _read_git_dir(root / ".git")
                if parsed is not None:
                    return parsed

    if commit is None and tag is None and describe is None:
        return _read_baked_file() or _read_archive_info()
    return {"commit": commit, "tag": tag, "describe": describe}


def clear_cache() -> None:
    """Clear the cached version metadata (used by tests)."""
    current.cache_clear()
