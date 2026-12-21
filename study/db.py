"""SQLite storage layer: schema, migrations and small data-access helpers.

All timestamps are stored as ISO-8601 strings in UTC with a fixed format
(``YYYY-MM-DDTHH:MM:SS+00:00``). Because the format is fixed and
lexicographically sortable, plain string comparison can be used for date
queries inside SQL.
"""

from __future__ import annotations

import os
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterable, Iterator

DB_ENV_VAR = "STUDY_TRACKER_DB"
DEFAULT_DB_NAME = "study.db"
DEFAULT_DB_DIR = ".study-tracker"

#: The database schema version, stored in ``PRAGMA user_version``.
SCHEMA_VERSION = 1

#: Ordered migrations. Index ``i`` upgrades the schema from version ``i`` to
#: version ``i + 1``. Never edit a migration that has shipped - append a new one.
MIGRATIONS: tuple[str, ...] = (
    """
    CREATE TABLE decks (
        id         INTEGER PRIMARY KEY AUTOINCREMENT,
        name       TEXT NOT NULL UNIQUE,
        created_at TEXT NOT NULL
    );

    CREATE TABLE cards (
        id         INTEGER PRIMARY KEY AUTOINCREMENT,
        deck_id    INTEGER NOT NULL REFERENCES decks(id) ON DELETE CASCADE,
        front      TEXT NOT NULL,
        back       TEXT NOT NULL,
        tags       TEXT NOT NULL DEFAULT '',
        created_at TEXT NOT NULL
    );

    CREATE INDEX idx_cards_deck ON cards(deck_id);

    CREATE TABLE reviews (
        id            INTEGER PRIMARY KEY AUTOINCREMENT,
        card_id       INTEGER NOT NULL REFERENCES cards(id) ON DELETE CASCADE,
        rating        INTEGER NOT NULL CHECK (rating BETWEEN 0 AND 5),
        ease          REAL NOT NULL,
        interval_days INTEGER NOT NULL,
        repetitions   INTEGER NOT NULL,
        due_at        TEXT NOT NULL,
        reviewed_at   TEXT NOT NULL
    );

    CREATE INDEX idx_reviews_card ON reviews(card_id, reviewed_at DESC);
    CREATE INDEX idx_reviews_due ON reviews(due_at);
    """,
)

#: A card joined with its most recent review (``NULL`` columns for new cards).
CARD_SELECT = """
SELECT c.id            AS id,
       c.front         AS front,
       c.back          AS back,
       c.tags          AS tags,
       c.created_at    AS created_at,
       d.name          AS deck,
       r.ease          AS ease,
       r.interval_days AS interval_days,
       r.repetitions   AS repetitions,
       r.due_at        AS due_at,
       r.reviewed_at   AS reviewed_at,
       r.rating        AS last_rating
FROM cards c
JOIN decks d ON d.id = c.deck_id
LEFT JOIN reviews r ON r.id = (
    SELECT id FROM reviews
    WHERE card_id = c.id
    ORDER BY reviewed_at DESC, id DESC
    LIMIT 1
)
"""


# --------------------------------------------------------------------------- #
# Time helpers (the storage format lives here, next to the schema)
# --------------------------------------------------------------------------- #
def utc_now() -> datetime:
    """Return the current time as an aware UTC datetime."""

    return datetime.now(timezone.utc)


def as_utc(value: datetime) -> datetime:
    """Treat naive datetimes as UTC and convert aware ones to UTC."""

    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


def to_iso(value: datetime) -> str:
    """Serialise a datetime to the canonical storage format."""

    return as_utc(value).isoformat(timespec="seconds")


def from_iso(value: str) -> datetime:
    """Parse a timestamp written by :func:`to_iso`."""

    return datetime.fromisoformat(value)


# --------------------------------------------------------------------------- #
# Connection handling
# --------------------------------------------------------------------------- #
def default_db_path() -> Path:
    """Return the database path from ``$STUDY_TRACKER_DB`` or the home directory."""

    configured = os.environ.get(DB_ENV_VAR)
    if configured:
        return Path(configured).expanduser()
    return Path.home() / DEFAULT_DB_DIR / DEFAULT_DB_NAME


def connect(path: str | Path) -> sqlite3.Connection:
    """Open ``path`` with row access by name and foreign keys enforced."""

    conn = sqlite3.connect(str(path))
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def migrate(conn: sqlite3.Connection) -> int:
    """Apply pending migrations and return the resulting schema version."""

    current = int(conn.execute("PRAGMA user_version").fetchone()[0])
    if current > len(MIGRATIONS):
        raise RuntimeError(
            f"database schema version {current} is newer than this build supports "
            f"({len(MIGRATIONS)}); please upgrade study-tracker-spaced"
        )
    for version in range(current + 1, len(MIGRATIONS) + 1):
        conn.executescript(MIGRATIONS[version - 1])
        conn.execute(f"PRAGMA user_version = {version}")
    conn.commit()
    return len(MIGRATIONS)


def init_db(path: str | Path) -> Path:
    """Create the database file (and parent directories) if needed."""

    path = Path(path).expanduser()
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = connect(path)
    try:
        migrate(conn)
    finally:
        conn.close()
    return path


@contextmanager
def open_db(path: str | Path, *, create: bool = True) -> Iterator[sqlite3.Connection]:
    """Context manager yielding a migrated connection.

    Commits on success, rolls back on any exception and always closes.
    """

    path = Path(path).expanduser()
    if create:
        path.parent.mkdir(parents=True, exist_ok=True)
    elif not path.exists():
        raise FileNotFoundError(f"database not found: {path}")

    conn = connect(path)
    try:
        migrate(conn)
        yield conn
        conn.commit()
    except BaseException:
        conn.rollback()
        raise
    finally:
        conn.close()


# --------------------------------------------------------------------------- #
# Data access
# --------------------------------------------------------------------------- #
def normalize_tags(tags: str | Iterable[str] | None) -> str:
    """Normalise tags to a deduplicated, comma separated string."""

    if tags is None:
        return ""
    if isinstance(tags, str):
        parts = tags.replace(";", ",").split(",")
    else:
        parts = list(tags)
    cleaned: list[str] = []
    for part in parts:
        tag = str(part).strip()
        if tag and tag not in cleaned:
            cleaned.append(tag)
    return ",".join(cleaned)


def get_or_create_deck(
    conn: sqlite3.Connection, name: str, *, created_at: datetime | None = None
) -> int:
    """Return the id of ``name``, creating the deck when it does not exist."""

    row = conn.execute("SELECT id FROM decks WHERE name = ?", (name,)).fetchone()
    if row is not None:
        return int(row["id"])
    cursor = conn.execute(
        "INSERT INTO decks (name, created_at) VALUES (?, ?)",
        (name, to_iso(created_at or utc_now())),
    )
    return int(cursor.lastrowid or 0)


def list_decks(conn: sqlite3.Connection) -> list[sqlite3.Row]:
    """Return every deck with its card count, alphabetically."""

    return conn.execute(
        """
        SELECT d.id, d.name, d.created_at, COUNT(c.id) AS cards
        FROM decks d
        LEFT JOIN cards c ON c.deck_id = d.id
        GROUP BY d.id
        ORDER BY d.name
        """
    ).fetchall()


def add_card(
    conn: sqlite3.Connection,
    front: str,
    back: str,
    *,
    deck: str = "default",
    tags: str | Iterable[str] | None = None,
    created_at: datetime | None = None,
) -> int:
    """Insert a card into ``deck`` (created on demand) and return its id."""

    front = (front or "").strip()
    back = (back or "").strip()
    if not front:
        raise ValueError("card front must not be empty")
    if not back:
        raise ValueError("card back must not be empty")

    created = created_at or utc_now()
    deck_id = get_or_create_deck(conn, deck, created_at=created)
    cursor = conn.execute(
        "INSERT INTO cards (deck_id, front, back, tags, created_at) VALUES (?, ?, ?, ?, ?)",
        (deck_id, front, back, normalize_tags(tags), to_iso(created)),
    )
    return int(cursor.lastrowid or 0)


def get_card(conn: sqlite3.Connection, card_id: int) -> sqlite3.Row | None:
    """Return one card joined with its latest review, or ``None``."""

    return conn.execute(CARD_SELECT + " WHERE c.id = ?", (card_id,)).fetchone()


def list_cards(conn: sqlite3.Connection, deck: str | None = None) -> list[sqlite3.Row]:
    """Return all cards (optionally filtered by deck), oldest first."""

    sql = CARD_SELECT
    params: tuple[object, ...] = ()
    if deck is not None:
        sql += " WHERE d.name = ?"
        params = (deck,)
    sql += " ORDER BY c.id"
    return conn.execute(sql, params).fetchall()


def card_count(conn: sqlite3.Connection, deck: str | None = None) -> int:
    """Count cards, optionally within a single deck."""

    if deck is None:
        row = conn.execute("SELECT COUNT(*) FROM cards").fetchone()
    else:
        row = conn.execute(
            "SELECT COUNT(*) FROM cards c JOIN decks d ON d.id = c.deck_id WHERE d.name = ?",
            (deck,),
        ).fetchone()
    return int(row[0])


def latest_review(conn: sqlite3.Connection, card_id: int) -> sqlite3.Row | None:
    """Return the most recent review of ``card_id``, or ``None``."""

    return conn.execute(
        "SELECT * FROM reviews WHERE card_id = ? ORDER BY reviewed_at DESC, id DESC LIMIT 1",
        (card_id,),
    ).fetchone()


def record_review(
    conn: sqlite3.Connection,
    card_id: int,
    *,
    rating: int,
    ease: float,
    interval_days: int,
    repetitions: int,
    due_at: datetime,
    reviewed_at: datetime,
) -> int:
    """Persist one review and return its id."""

    cursor = conn.execute(
        """
        INSERT INTO reviews (card_id, rating, ease, interval_days, repetitions, due_at, reviewed_at)
        VALUES (?, ?, ?, ?, ?, ?, ?)
        """,
        (
            card_id,
            int(rating),
            float(ease),
            int(interval_days),
            int(repetitions),
            to_iso(due_at),
            to_iso(reviewed_at),
        ),
    )
    return int(cursor.lastrowid or 0)


def delete_card(conn: sqlite3.Connection, card_id: int) -> bool:
    """Delete a card (and its reviews). Returns ``True`` when a row was removed."""

    cursor = conn.execute("DELETE FROM cards WHERE id = ?", (card_id,))
    return cursor.rowcount > 0
