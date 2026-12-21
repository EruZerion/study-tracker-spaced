"""Tests for due-card queries and review scheduling with an injected clock."""

from __future__ import annotations

import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

from study import db, scheduler
from study.sm2 import DEFAULT_EASE

NOW = datetime(2026, 3, 1, 9, 0, tzinfo=timezone.utc)


class SchedulerTestCase(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.path = Path(self._tmp.name) / "study.db"
        db.init_db(self.path)
        self.conn = db.connect(self.path)
        self.addCleanup(self.conn.close)

    def add_card(self, front="front", back="back", deck="default"):
        return db.add_card(self.conn, front, back, deck=deck)


class DueCardsTests(SchedulerTestCase):
    def test_new_card_is_due_immediately(self):
        card_id = self.add_card()
        rows = scheduler.due_cards(self.conn, NOW)
        self.assertEqual([row["id"] for row in rows], [card_id])
        self.assertIsNone(rows[0]["due_at"])

    def test_overdue_card_is_due_and_future_card_is_not(self):
        overdue = self.add_card("overdue")
        future = self.add_card("future")
        db.record_review(
            self.conn, overdue, rating=5, ease=2.5, interval_days=1, repetitions=1,
            due_at=NOW - timedelta(hours=2), reviewed_at=NOW - timedelta(days=1),
        )
        db.record_review(
            self.conn, future, rating=5, ease=2.5, interval_days=6, repetitions=2,
            due_at=NOW + timedelta(days=2), reviewed_at=NOW - timedelta(days=4),
        )
        rows = scheduler.due_cards(self.conn, NOW)
        self.assertEqual([row["front"] for row in rows], ["overdue"])

    def test_most_overdue_cards_come_first(self):
        self.add_card("later")
        self.add_card("sooner")
        ids = {row["front"]: row["id"] for row in db.list_cards(self.conn)}
        db.record_review(
            self.conn, ids["later"], rating=5, ease=2.5, interval_days=3, repetitions=2,
            due_at=NOW - timedelta(hours=1), reviewed_at=NOW - timedelta(days=1),
        )
        db.record_review(
            self.conn, ids["sooner"], rating=5, ease=2.5, interval_days=3, repetitions=2,
            due_at=NOW - timedelta(days=3), reviewed_at=NOW - timedelta(days=5),
        )
        rows = scheduler.due_cards(self.conn, NOW)
        self.assertEqual([row["front"] for row in rows], ["sooner", "later"])

    def test_deck_filter_and_limit(self):
        self.add_card("a", deck="one")
        self.add_card("b", deck="one")
        self.add_card("c", deck="two")
        self.assertEqual(len(scheduler.due_cards(self.conn, NOW)), 3)
        self.assertEqual(len(scheduler.due_cards(self.conn, NOW, deck="one")), 2)
        self.assertEqual(len(scheduler.due_cards(self.conn, NOW, limit=1)), 1)
        self.assertEqual(scheduler.due_cards(self.conn, NOW, deck="missing"), [])

    def test_next_review_at(self):
        self.assertIsNone(scheduler.next_review_at(self.conn, NOW))

        card_id = self.add_card()
        scheduler.schedule_card(self.conn, card_id, 5, NOW)
        self.assertEqual(scheduler.next_review_at(self.conn, NOW), NOW + timedelta(days=1))

        # The card is overdue relative to a later clock: nothing is pending in
        # the future until it is reviewed again.
        later = NOW + timedelta(days=5)
        self.assertIsNone(scheduler.next_review_at(self.conn, later))


class ScheduleCardTests(SchedulerTestCase):
    def test_first_success_schedules_the_card_for_tomorrow(self):
        card_id = self.add_card()
        outcome = scheduler.schedule_card(self.conn, card_id, 5, NOW)

        self.assertEqual(outcome.state.interval_days, 1)
        self.assertEqual(outcome.state.repetitions, 1)
        self.assertAlmostEqual(outcome.state.ease, 2.6)
        self.assertEqual(outcome.due_at, NOW + timedelta(days=1))
        self.assertEqual(scheduler.due_cards(self.conn, NOW), [])
        self.assertEqual(len(scheduler.due_cards(self.conn, NOW + timedelta(days=1))), 1)

    def test_second_success_uses_the_six_day_interval(self):
        card_id = self.add_card()
        scheduler.schedule_card(self.conn, card_id, 5, NOW)
        outcome = scheduler.schedule_card(self.conn, card_id, 5, NOW + timedelta(days=1))
        self.assertEqual(outcome.state.interval_days, 6)
        self.assertEqual(outcome.due_at, NOW + timedelta(days=7))

    def test_review_row_is_persisted(self):
        card_id = self.add_card()
        outcome = scheduler.schedule_card(self.conn, card_id, 4, NOW)
        row = db.latest_review(self.conn, card_id)

        self.assertEqual(row["id"], outcome.review_id)
        self.assertEqual(row["rating"], 4)
        self.assertEqual(row["interval_days"], 1)
        self.assertEqual(row["repetitions"], 1)
        self.assertAlmostEqual(row["ease"], DEFAULT_EASE)
        self.assertEqual(row["due_at"], db.to_iso(NOW + timedelta(days=1)))
        self.assertEqual(row["reviewed_at"], db.to_iso(NOW))

    def test_failed_review_schedules_the_card_for_tomorrow_and_resets(self):
        card_id = self.add_card()
        for offset in range(3):
            scheduler.schedule_card(self.conn, card_id, 5, NOW + timedelta(days=offset))
        self.assertEqual(scheduler.state_for_card(self.conn, card_id).repetitions, 3)

        outcome = scheduler.schedule_card(self.conn, card_id, 1, NOW + timedelta(days=3))
        self.assertEqual(outcome.state.repetitions, 0)
        self.assertEqual(outcome.state.interval_days, 1)
        self.assertEqual(outcome.due_at, NOW + timedelta(days=4))

    def test_state_for_new_card_is_default(self):
        card_id = self.add_card()
        state = scheduler.state_for_card(self.conn, card_id)
        self.assertEqual(state.ease, DEFAULT_EASE)
        self.assertEqual(state.repetitions, 0)
        self.assertEqual(state.interval_days, 0)

    def test_unknown_card_raises(self):
        with self.assertRaises(LookupError):
            scheduler.schedule_card(self.conn, 999, 5, NOW)

    def test_invalid_rating_propagates(self):
        card_id = self.add_card()
        with self.assertRaises(ValueError):
            scheduler.schedule_card(self.conn, card_id, 9, NOW)
        count = self.conn.execute("SELECT COUNT(*) FROM reviews").fetchone()[0]
        self.assertEqual(count, 0)


if __name__ == "__main__":
    unittest.main()
