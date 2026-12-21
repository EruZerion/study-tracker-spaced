"""CSV import and export with strict header validation.

The exported format is::

    front,back,tags

On import the header is validated first: ``front`` and ``back`` are required,
``tags`` is optional, any other column is rejected. Column order does not
matter and names are case-insensitive.
"""

from __future__ import annotations

import csv
import sqlite3
from datetime import datetime
from pathlib import Path

from . import db

REQUIRED_COLUMNS = ("front", "back")
OPTIONAL_COLUMNS = ("tags",)
KNOWN_COLUMNS = REQUIRED_COLUMNS + OPTIONAL_COLUMNS


class CsvFormatError(ValueError):
    """Raised when a CSV file does not match the expected format."""


def validate_header(fieldnames: list[str] | tuple[str, ...] | None) -> list[str]:
    """Validate CSV header names and return them normalised (lowercase, stripped)."""

    if not fieldnames:
        raise CsvFormatError("CSV file is empty or has no header row")

    normalised = [(name or "").strip().lower() for name in fieldnames]
    if any(not name for name in normalised):
        raise CsvFormatError("CSV header contains an empty column name")

    duplicates = sorted({name for name in normalised if normalised.count(name) > 1})
    if duplicates:
        raise CsvFormatError("CSV header contains duplicate column(s): " + ", ".join(duplicates))

    missing = [name for name in REQUIRED_COLUMNS if name not in normalised]
    if missing:
        raise CsvFormatError("CSV header is missing required column(s): " + ", ".join(missing))

    unknown = [name for name in normalised if name not in KNOWN_COLUMNS]
    if unknown:
        raise CsvFormatError(
            "CSV header contains unknown column(s): "
            + ", ".join(unknown)
            + " (allowed: "
            + ", ".join(KNOWN_COLUMNS)
            + ")"
        )
    return normalised


def export_cards(
    conn: sqlite3.Connection,
    path: str | Path,
    *,
    deck: str | None = None,
) -> int:
    """Write cards to ``path`` and return how many rows were written."""

    rows = db.list_cards(conn, deck=deck)
    path = Path(path)
    if path.parent and not path.parent.exists():
        path.parent.mkdir(parents=True, exist_ok=True)

    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(KNOWN_COLUMNS), extrasaction="ignore")
        writer.writeheader()
        for row in rows:
            writer.writerow(
                {"front": row["front"], "back": row["back"], "tags": row["tags"] or ""}
            )
    return len(rows)


def import_cards(
    conn: sqlite3.Connection,
    path: str | Path,
    *,
    deck: str = "default",
    created_at: datetime | None = None,
) -> int:
    """Import cards from ``path`` into ``deck`` and return how many were added."""

    path = Path(path)
    if not path.exists():
        raise FileNotFoundError(f"CSV file not found: {path}")

    imported = 0
    with path.open("r", encoding="utf-8-sig", newline="") as handle:
        reader = csv.DictReader(handle)
        header = validate_header(reader.fieldnames)
        has_tags = "tags" in header

        for line_number, raw in enumerate(reader, start=2):
            row = {
                (key or "").strip().lower(): (value or "").strip()
                for key, value in raw.items()
                if key is not None
            }
            front = row.get("front", "")
            back = row.get("back", "")
            if not front and not back and not (row.get("tags") or ""):
                continue  # skip fully blank lines
            if not front:
                raise CsvFormatError(f"line {line_number}: 'front' must not be empty")
            if not back:
                raise CsvFormatError(f"line {line_number}: 'back' must not be empty")
            db.add_card(
                conn,
                front,
                back,
                deck=deck,
                tags=row.get("tags", "") if has_tags else "",
                created_at=created_at,
            )
            imported += 1
    return imported
