"""Statistics computed from the review log.

All functions take explicit dates/datetimes so they are deterministic in tests.
Timestamps are stored in UTC, therefore "today" is the UTC date unless the
caller passes something else.
"""

from __future__ import annotations

import sqlite3
from datetime import date, datetime, timedelta

from . import db

#: A rating of 3 or more counts as a successful recall.
PASSING_RATING = 3


def _due_date_expr() -> str:
    return "substr(due_at, 1, 10)"


def cards_due_today(conn: sqlite3.Connection, today: date, *, deck: str | None = None) -> int:
    """Count cards due on or before ``today`` (overdue cards included)."""

    sql = (
        f"SELECT COUNT(*) FROM ({db.CARD_SELECT}) "
        f"WHERE (due_at IS NULL OR {_due_date_expr()} <= ?)"
    )
    params: list[object] = [today.isoformat()]
    if deck is not None:
        sql += " AND deck = ?"
        params.append(deck)
    return int(conn.execute(sql, params).fetchone()[0])


def total_reviews(conn: sqlite3.Connection) -> int:
    """Return the number of reviews ever recorded."""

    return int(conn.execute("SELECT COUNT(*) FROM reviews").fetchone()[0])


def retention_rate(conn: sqlite3.Connection, *, since: datetime | None = None) -> float | None:
    """Return the share of reviews rated 3 or higher, or ``None`` without data."""

    sql = (
        "SELECT COUNT(*) AS total, "
        "COALESCE(SUM(CASE WHEN rating >= ? THEN 1 ELSE 0 END), 0) AS passed "
        "FROM reviews"
    )
    params: list[object] = [PASSING_RATING]
    if since is not None:
        sql += " WHERE reviewed_at >= ?"
        params.append(db.to_iso(since))
    row = conn.execute(sql, params).fetchone()
    total = int(row["total"])
    if total == 0:
        return None
    return int(row["passed"]) / total


def streak(conn: sqlite3.Connection, today: date) -> int:
    """Return consecutive days with at least one review, ending today (or yesterday).

    A streak is still alive while today has no review yet: in that case the
    count starts from yesterday.
    """

    rows = conn.execute(
        "SELECT DISTINCT substr(reviewed_at, 1, 10) AS day FROM reviews"
    ).fetchall()
    days = {date.fromisoformat(row["day"]) for row in rows}
    if not days:
        return 0

    cursor = today if today in days else today - timedelta(days=1)
    count = 0
    while cursor in days:
        count += 1
        cursor -= timedelta(days=1)
    return count


def forecast(conn: sqlite3.Connection, today: date, days: int = 7) -> list[tuple[date, int]]:
    """Return ``(date, due cards)`` for each of the next ``days`` days.

    The window starts at ``today``; overdue cards are counted in the first
    bucket because they are due right now.
    """

    if days < 0:
        raise ValueError("days must not be negative")

    buckets: dict[date, int] = {today + timedelta(days=offset): 0 for offset in range(days)}
    if not buckets:
        return []

    rows = conn.execute(f"SELECT due_at FROM ({db.CARD_SELECT}) WHERE due_at IS NOT NULL").fetchall()
    for row in rows:
        due = date.fromisoformat(row["due_at"][:10])
        if due <= today:
            buckets[today] += 1
        elif due in buckets:
            buckets[due] += 1
    return sorted(buckets.items())
