"""Tests for the SQLite storage layer (schema, migrations, context manager)."""

from __future__ import annotations

import sqlite3
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path

from study import db


class DatabaseTestCase(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.path = Path(self._tmp.name) / "nested" / "study.db"


class InitTests(DatabaseTestCase):
    def test_init_db_creates_file_and_schema(self):
        returned = db.init_db(self.path)
        self.assertEqual(returned, self.path)
        self.assertTrue(self.path.exists())

        with db.open_db(self.path) as conn:
            self.assertEqual(conn.execute("PRAGMA user_version").fetchone()[0], db.SCHEMA_VERSION)
            tables = {
                row[0]
                for row in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'")
            }
        self.assertTrue({"decks", "cards", "reviews"} <= tables)

    def test_migrations_are_idempotent(self):
        for _ in range(3):
            db.init_db(self.path)
        with db.open_db(self.path) as conn:
            self.assertEqual(conn.execute("PRAGMA user_version").fetchone()[0], db.SCHEMA_VERSION)

    def test_open_db_missing_file_without_create(self):
        with self.assertRaises(FileNotFoundError):
            with db.open_db(self.path, create=False):
                pass

    def test_foreign_keys_are_enabled(self):
        with db.open_db(self.path) as conn:
            self.assertEqual(conn.execute("PRAGMA foreign_keys").fetchone()[0], 1)


class ContextManagerTests(DatabaseTestCase):
    def test_commits_on_success(self):
        with db.open_db(self.path) as conn:
            db.add_card(conn, "hola", "hello", deck="spanish")
        with db.open_db(self.path) as conn:
            self.assertEqual(db.card_count(conn), 1)

    def test_rolls_back_on_exception(self):
        with self.assertRaises(RuntimeError):
            with db.open_db(self.path) as conn:
                db.add_card(conn, "hola", "hello")
                raise RuntimeError("boom")
        with db.open_db(self.path) as conn:
            self.assertEqual(db.card_count(conn), 0)

    def test_connection_is_closed_afterwards(self):
        with db.open_db(self.path) as conn:
            pass
        with self.assertRaises(sqlite3.ProgrammingError):
            conn.execute("SELECT 1")


class CardTests(DatabaseTestCase):
    def test_add_and_get_card(self):
        now = datetime(2026, 1, 2, 3, 4, 5, tzinfo=timezone.utc)
        with db.open_db(self.path) as conn:
            card_id = db.add_card(
                conn, " capital of France? ", "Paris", deck="geo", tags="europe, french,europe",
                created_at=now,
            )
            card = db.get_card(conn, card_id)

        self.assertEqual(card["front"], "capital of France?")
        self.assertEqual(card["back"], "Paris")
        self.assertEqual(card["tags"], "europe,french")
        self.assertEqual(card["deck"], "geo")
        self.assertEqual(card["created_at"], "2026-01-02T03:04:05+00:00")
        self.assertIsNone(card["due_at"])

    def test_deck_is_created_once(self):
        with db.open_db(self.path) as conn:
            db.add_card(conn, "a", "b", deck="shared")
            db.add_card(conn, "c", "d", deck="shared")
            decks = db.list_decks(conn)
        self.assertEqual(len(decks), 1)
        self.assertEqual(decks[0]["cards"], 2)

    def test_empty_front_or_back_is_rejected(self):
        with db.open_db(self.path) as conn:
            with self.assertRaises(ValueError):
                db.add_card(conn, "   ", "answer")
            with self.assertRaises(ValueError):
                db.add_card(conn, "question", "")

    def test_list_cards_filters_by_deck(self):
        with db.open_db(self.path) as conn:
            db.add_card(conn, "a", "1", deck="one")
            db.add_card(conn, "b", "2", deck="two")
            self.assertEqual(len(db.list_cards(conn)), 2)
            only = db.list_cards(conn, deck="two")
        self.assertEqual([row["front"] for row in only], ["b"])

    def test_deleting_a_deck_cascades_to_cards_and_reviews(self):
        with db.open_db(self.path) as conn:
            card_id = db.add_card(conn, "a", "b")
            db.record_review(
                conn,
                card_id,
                rating=5,
                ease=2.6,
                interval_days=1,
                repetitions=1,
                due_at=datetime(2026, 1, 3, tzinfo=timezone.utc),
                reviewed_at=datetime(2026, 1, 2, tzinfo=timezone.utc),
            )
            conn.execute("DELETE FROM decks")
        with db.open_db(self.path) as conn:
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM cards").fetchone()[0], 0)
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM reviews").fetchone()[0], 0)

    def test_delete_card(self):
        with db.open_db(self.path) as conn:
            card_id = db.add_card(conn, "a", "b")
            self.assertTrue(db.delete_card(conn, card_id))
            self.assertFalse(db.delete_card(conn, card_id))
            self.assertEqual(db.card_count(conn), 0)

    def test_latest_review_returns_most_recent(self):
        with db.open_db(self.path) as conn:
            card_id = db.add_card(conn, "a", "b")
            for day, rating in ((1, 5), (2, 2)):
                db.record_review(
                    conn,
                    card_id,
                    rating=rating,
                    ease=2.5,
                    interval_days=day,
                    repetitions=day,
                    due_at=datetime(2026, 1, day + 1, tzinfo=timezone.utc),
                    reviewed_at=datetime(2026, 1, day, tzinfo=timezone.utc),
                )
            latest = db.latest_review(conn, card_id)
        self.assertEqual(latest["rating"], 2)
        self.assertEqual(latest["interval_days"], 2)


class TimeHelperTests(unittest.TestCase):
    def test_naive_datetimes_are_treated_as_utc(self):
        naive = datetime(2026, 5, 1, 10, 30)
        self.assertEqual(db.to_iso(naive), "2026-05-01T10:30:00+00:00")

    def test_aware_datetimes_are_converted_to_utc(self):
        from datetime import timedelta

        shifted = datetime(2026, 5, 1, 17, 30, tzinfo=timezone(timedelta(hours=7)))
        self.assertEqual(db.to_iso(shifted), "2026-05-01T10:30:00+00:00")

    def test_roundtrip(self):
        value = datetime(2026, 5, 1, 10, 30, tzinfo=timezone.utc)
        self.assertEqual(db.from_iso(db.to_iso(value)), value)


if __name__ == "__main__":
    unittest.main()
