"""Totals of stored LLM usage, per chat, user and tag (ADR 0025, 0093)."""

from datetime import datetime, timezone
from typing import Any, Callable, Dict, Iterable, List, Optional
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from sqlalchemy.orm import Query, Session, defer

from common import models

_COUNTS = (
    "input_tokens",
    "output_tokens",
    "cached_input_tokens",
    "cache_write_tokens",
    "reasoning_tokens",
)


def _empty_totals() -> Dict[str, Any]:
    totals: Dict[str, Any] = {name: 0 for name in _COUNTS}
    totals.update(
        estimated_cost_usd=0.0, unpriced_count=0, task_count=0, request_count=0
    )
    return totals


def _add(totals: Dict[str, Any], row: models.LlmUsage) -> None:
    for name in _COUNTS:
        totals[name] += getattr(row, name) or 0
    if row.estimated_cost_usd is None:
        totals["unpriced_count"] += 1
    else:
        totals["estimated_cost_usd"] += row.estimated_cost_usd
    totals["task_count"] += 1
    totals["request_count"] += row.iteration_count or 1


def summarize(rows: Iterable[models.LlmUsage]) -> Dict[str, Any]:
    totals = _empty_totals()
    for row in rows:
        _add(totals, row)
    return totals


def chat_usage(db: Session, chat_id: int) -> Dict[str, Any]:
    """Every usage entry of a chat, oldest first, with their totals."""
    rows = (
        db.query(models.LlmUsage)
        .filter(models.LlmUsage.chat_id == chat_id)
        .order_by(models.LlmUsage.created_at.asc(), models.LlmUsage.id.asc())
        .all()
    )
    entries = [
        {
            "id": row.id,
            "message_id": row.message_id,
            "chat_id": row.chat_id,
            "purpose": row.purpose,
            "provider": row.provider,
            "model": row.model,
            **{name: getattr(row, name) or 0 for name in _COUNTS},
            "iteration_count": row.iteration_count or 1,
            "calls": row.calls or [],
            "estimated_cost_usd": row.estimated_cost_usd,
            "created_at": row.created_at,
        }
        for row in rows
    ]
    return {"totals": summarize(rows), "entries": entries}


def _zone(tz: Optional[str]) -> ZoneInfo:
    try:
        return ZoneInfo(tz or "UTC")
    except (ZoneInfoNotFoundError, ValueError):
        return ZoneInfo("UTC")


def _by_cost(item: Dict[str, Any]) -> tuple:
    return (
        -item["estimated_cost_usd"],
        -(item["input_tokens"] + item["output_tokens"]),
    )


def _grouped(
    rows: Iterable[models.LlmUsage],
    key_of: Callable[[models.LlmUsage], Any],
    label_of: Callable[[models.LlmUsage], Dict[str, Any]],
) -> List[Dict[str, Any]]:
    """Totals per `key_of(row)`, in order of first appearance."""
    groups: Dict[Any, Dict[str, Any]] = {}
    for row in rows:
        key = key_of(row)
        if key not in groups:
            groups[key] = {**_empty_totals(), **label_of(row)}
        _add(groups[key], row)
    return list(groups.values())


def _by_model(rows: Iterable[models.LlmUsage]) -> List[Dict[str, Any]]:
    groups = _grouped(
        rows,
        lambda row: (row.provider, row.model),
        lambda row: {"provider": row.provider, "model": row.model},
    )
    return sorted(groups, key=_by_cost)


def _by_day(rows: Iterable[models.LlmUsage], tz: Optional[str]) -> List[Dict[str, Any]]:
    zone = _zone(tz)

    def day(row: models.LlmUsage) -> str:
        created = row.created_at
        if created.tzinfo is None:  # SQLite drops the zone; stored times are UTC
            created = created.replace(tzinfo=timezone.utc)
        return created.astimezone(zone).date().isoformat()

    return _grouped(rows, day, lambda row: {"date": day(row)})


def _in_period(query: Query, since: Optional[datetime], until: Optional[datetime]):
    """Limit a usage query to `since` <= created_at < `until`."""
    if since is not None:
        query = query.filter(models.LlmUsage.created_at >= since)
    if until is not None:
        query = query.filter(models.LlmUsage.created_at < until)
    return query


def user_usage(
    db: Session,
    user_id: int,
    since: Optional[datetime] = None,
    tz: Optional[str] = None,
) -> Dict[str, Any]:
    """A user's usage since `since`, totalled overall, per model, per chat and per day.

    Days are calendar days in `tz` (an IANA name; UTC when unknown). Models and
    chats are ordered by cost, then by tokens; days oldest first.
    """
    query = (
        db.query(models.LlmUsage, models.Chat.name)
        .outerjoin(models.Chat, models.Chat.id == models.LlmUsage.chat_id)
        .filter(models.LlmUsage.user_id == user_id)
    )
    results = (
        _in_period(query, since, None).order_by(models.LlmUsage.created_at.asc()).all()
    )
    rows = [row for row, _ in results]
    chat_names = {row.chat_id: name for row, name in results}
    by_chat = _grouped(
        rows,
        lambda row: row.chat_id,
        lambda row: {"chat_id": row.chat_id, "chat_name": chat_names[row.chat_id]},
    )
    return {
        "since": since,
        "totals": summarize(rows),
        "by_model": _by_model(rows),
        "by_chat": sorted(by_chat, key=_by_cost),
        "by_day": _by_day(rows, tz),
    }


def _everyone_or(db: Session, user_id: Optional[int]) -> Query:
    query = db.query(models.LlmUsage).options(defer(models.LlmUsage.calls))
    return query if user_id is None else query.filter_by(user_id=user_id)


def all_usage(
    db: Session,
    since: Optional[datetime] = None,
    until: Optional[datetime] = None,
    tz: Optional[str] = None,
    user_id: Optional[int] = None,
) -> Dict[str, Any]:
    """Usage of everyone, or of `user_id`, per user, chat, model and day (ADR 0093).

    `until` is exclusive. Usage whose account was deleted has no username.
    """
    query = _everyone_or(db, user_id)
    rows = (
        _in_period(query, since, until).order_by(models.LlmUsage.created_at.asc()).all()
    )
    usernames = dict(db.query(models.User.id, models.User.username).all())
    chat_names = dict(db.query(models.Chat.id, models.Chat.name).all())
    by_chat = _grouped(
        [row for row in rows if row.chat_id is not None],
        lambda row: row.chat_id,
        lambda row: {
            "chat_id": row.chat_id,
            "chat_name": chat_names.get(row.chat_id),
            "username": usernames.get(row.user_id),
        },
    )
    by_user = _grouped(
        rows,
        lambda row: row.user_id,
        lambda row: {"user_id": row.user_id, "username": usernames.get(row.user_id)},
    )
    return {
        "since": since,
        "until": until,
        "totals": summarize(rows),
        "by_user": sorted(by_user, key=_by_cost),
        "by_chat": sorted(by_chat, key=_by_cost),
        "by_model": _by_model(rows),
        "by_day": _by_day(rows, tz),
    }


def tag_usage(db: Session, user_id: Optional[int] = None) -> List[Dict[str, Any]]:
    """Each usage tag, oldest first, with what was spent from it (ADR 0093).

    `section` runs until the next tag; `to_date` is everything since the tag.
    """
    tags = (
        db.query(models.UsageTag)
        .order_by(models.UsageTag.starts_at, models.UsageTag.id)
        .all()
    )
    out = []
    for index, tag in enumerate(tags):
        ends_at = tags[index + 1].starts_at if index + 1 < len(tags) else None
        query = _everyone_or(db, user_id)
        out.append(
            {
                "id": tag.id,
                "name": tag.name,
                "starts_at": tag.starts_at,
                "ends_at": ends_at,
                "section": summarize(_in_period(query, tag.starts_at, ends_at)),
            }
        )
    running = _empty_totals()
    for item in reversed(out):
        running = {key: running[key] + item["section"][key] for key in running}
        item["to_date"] = running
    return out
