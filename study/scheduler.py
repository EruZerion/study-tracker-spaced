"""Due-card queries and review scheduling.

Every function takes the current time as an argument (an *injected clock*), so
tests can pin it to a fixed datetime instead of sleeping or mocking
``datetime.now``.
"""

from __future__ import annotations

import sqlite3
from dataclasses import dataclass
from datetime import datetime, timedelta

from . import db
from .sm2 import CardState, next_state


@dataclass(frozen=True)
class ScheduledReview:
    """Outcome of reviewing one card."""

    review_id: int
    card_id: int
    rating: int
    state: CardState
    due_at: datetime
    reviewed_at: datetime


def state_for_card(conn: sqlite3.Connection, card_id: int) -> CardState:
    """Return the SM-2 state of ``card_id`` (a fresh state for new cards)."""

    row = db.latest_review(conn, card_id)
    if row is None:
        return CardState()
    return CardState(
        ease=float(row["ease"]),
        interval_days=int(row["interval_days"]),
        repetitions=int(row["repetitions"]),
    )


def due_cards(
    conn: sqlite3.Connection,
    now: datetime,
    *,
    deck: str | None = None,
    limit: int | None = None,
) -> list[sqlite3.Row]:
    """Return cards that are due at ``now``, most overdue first.

    Cards that were never reviewed are always due.
    """

    sql = db.CARD_SELECT + " WHERE (r.due_at IS NULL OR r.due_at <= ?)"
    params: list[object] = [db.to_iso(now)]
    if deck is not None:
        sql += " AND d.name = ?"
        params.append(deck)
    sql += " ORDER BY COALESCE(r.due_at, '') ASC, c.id ASC"
    if limit is not None:
        sql += " LIMIT ?"
        params.append(max(0, int(limit)))
    return conn.execute(sql, params).fetchall()


def next_review_at(conn: sqlite3.Connection, now: datetime) -> datetime | None:
    """Return the earliest future due time, or ``None`` when no card is waiting."""

    row = conn.execute(
        f"SELECT MIN(due_at) AS due FROM ({db.CARD_SELECT}) WHERE due_at IS NOT NULL AND due_at > ?",
        (db.to_iso(now),),
    ).fetchone()
    if row is None or row["due"] is None:
        return None
    return db.from_iso(row["due"])


def schedule_card(
    conn: sqlite3.Connection, card_id: int, rating: int, now: datetime
) -> ScheduledReview:
    """Apply SM-2 to ``card_id`` with ``rating`` and store the review."""

    card = db.get_card(conn, card_id)
    if card is None:
        raise LookupError(f"card {card_id} does not exist")

    state = next_state(state_for_card(conn, card_id), rating)
    due_at = db.as_utc(now) + timedelta(days=state.interval_days)
    review_id = db.record_review(
        conn,
        card_id,
        rating=rating,
        ease=state.ease,
        interval_days=state.interval_days,
        repetitions=state.repetitions,
        due_at=due_at,
        reviewed_at=now,
    )
    return ScheduledReview(
        review_id=review_id,
        card_id=card_id,
        rating=rating,
        state=state,
        due_at=due_at,
        reviewed_at=db.as_utc(now),
    )
