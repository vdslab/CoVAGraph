"""Who may read every chat: the usernames in ADMIN_USERNAMES (ADR 0075).

Read on every call, so a change to the environment needs only a restart and
no migration.
"""

import os


def admin_usernames() -> frozenset[str]:
    raw = os.getenv("ADMIN_USERNAMES") or ""
    return frozenset(name.strip() for name in raw.split(",") if name.strip())


def is_admin(username: str) -> bool:
    return username in admin_usernames()
