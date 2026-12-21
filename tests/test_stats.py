"""Tests for retention, streak, due-today and forecast statistics."""

from __future__ import annotations

import tempfile
import unittest
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

from study import db, stats

TODAY = date(2026, 3, 10)


def at(day: int, hour: int = 12) -> datetime:
    return datetime(2026, 3, day, hour, tzinfo=timezone.utc)


class StatsTestCase(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.path = Path(self._tmp.name) / "study.db"
        db.init_db(self.path)
        self.conn = db.connect(self.path)
        self.addCleanup(self.conn.close)

    def add_card(self, front="front", due_at=None, rating=5, reviewed_at=None):
        card_id = db.add_card(self.conn, front, "back")
        if due_at is not None:
            db.record_review(
                self.conn,
                card_id,
                rating=rating,
                ease=2.5,
                interval_days=1,
                repetitions=1,
                due_at=due_at,
                reviewed_at=reviewed_at or at(1),
            )
        return card_id


class DueTodayTests(StatsTestCase):
    def test_counts_new_overdue_and_today_cards(self):
        self.add_card("new")
        self.add_card("overdue", due_at=at(9))
        self.add_card("today", due_at=at(10, hour=23))
        self.add_card("tomorrow", due_at=at(11))
        self.assertEqual(stats.cards_due_today(self.conn, TODAY), 3)

    def test_deck_filter(self):
        db.add_card(self.conn, "a", "b", deck="one")
        db.add_card(self.conn, "c", "d", deck="two")
        self.assertEqual(stats.cards_due_today(self.conn, TODAY, deck="one"), 1)
        self.assertEqual(stats.cards_due_today(self.conn, TODAY, deck="none"), 0)

    def test_empty_database(self):
        self.assertEqual(stats.cards_due_today(self.conn, TODAY), 0)


class RetentionTests(StatsTestCase):
    def test_no_reviews_returns_none(self):
        self.assertIsNone(stats.retention_rate(self.conn))

    def test_share_of_passing_reviews(self):
        card = self.add_card("a")
        for day, rating in ((1, 5), (2, 4), (3, 2), (4, 3)):
            db.record_review(
                self.conn, card, rating=rating, ease=2.5, interval_days=1, repetitions=1,
                due_at=at(day + 1), reviewed_at=at(day),
            )
        self.assertAlmostEqual(stats.retention_rate(self.conn), 0.75)
        self.assertEqual(stats.total_reviews(self.conn), 4)

    def test_since_filter(self):
        card = self.add_card("a")
        db.record_review(
            self.conn, card, rating=5, ease=2.5, interval_days=1, repetitions=1,
            due_at=at(2), reviewed_at=at(1),
        )
        db.record_review(
            self.conn, card, rating=0, ease=2.5, interval_days=1, repetitions=0,
            due_at=at(4), reviewed_at=at(3),
        )
        self.assertAlmostEqual(stats.retention_rate(self.conn, since=at(2)), 0.0)
        self.assertAlmostEqual(stats.retention_rate(self.conn, since=at(1)), 0.5)


class StreakTests(StatsTestCase):
    def test_no_reviews(self):
        self.assertEqual(stats.streak(self.conn, TODAY), 0)

    def test_consecutive_days_ending_today(self):
        card = self.add_card("a")
        for day in (8, 9, 10):
            db.record_review(
                self.conn, card, rating=5, ease=2.5, interval_days=1, repetitions=1,
                due_at=at(day + 1), reviewed_at=at(day),
            )
        self.assertEqual(stats.streak(self.conn, TODAY), 3)

    def test_gap_breaks_the_streak(self):
        card = self.add_card("a")
        for day in (5, 8, 9, 10):
            db.record_review(
                self.conn, card, rating=5, ease=2.5, interval_days=1, repetitions=1,
                due_at=at(day + 1), reviewed_at=at(day),
            )
        self.assertEqual(stats.streak(self.conn, TODAY), 3)

    def test_streak_survives_until_today_is_reviewed(self):
        card = self.add_card("a")
        for day in (8, 9):
            db.record_review(
                self.conn, card, rating=5, ease=2.5, interval_days=1, repetitions=1,
                due_at=at(day + 1), reviewed_at=at(day),
            )
        self.assertEqual(stats.streak(self.conn, TODAY), 2)

    def test_old_reviews_do_not_count(self):
        card = self.add_card("a")
        db.record_review(
            self.conn, card, rating=5, ease=2.5, interval_days=1, repetitions=1,
            due_at=at(5), reviewed_at=at(3),
        )
        self.assertEqual(stats.streak(self.conn, TODAY), 0)

    def test_multiple_reviews_on_one_day_count_once(self):
        card = self.add_card("a")
        for hour in (8, 12, 20):
            db.record_review(
                self.conn, card, rating=5, ease=2.5, interval_days=1, repetitions=1,
                due_at=at(11), reviewed_at=at(10, hour=hour),
            )
        self.assertEqual(stats.streak(self.conn, TODAY), 1)


class ForecastTests(StatsTestCase):
    def test_seven_day_buckets_with_overdue_rolled_into_today(self):
        self.add_card("new")  # never reviewed -> not scheduled
        self.add_card("overdue", due_at=at(9))
        self.add_card("today", due_at=at(10, hour=8))
        self.add_card("in two days", due_at=at(12))
        self.add_card("too far", due_at=at(20))

        entries = stats.forecast(self.conn, TODAY, days=7)
        self.assertEqual(len(entries), 7)
        self.assertEqual(entries[0], (TODAY, 2))
        self.assertEqual(entries[1], (date(2026, 3, 11), 0))
        self.assertEqual(entries[2], (date(2026, 3, 12), 1))
        self.assertEqual(sum(count for _, count in entries), 3)

    def test_custom_window(self):
        self.add_card("today", due_at=at(10, hour=8))
        self.assertEqual(stats.forecast(self.conn, TODAY, days=1), [(TODAY, 1)])
        self.assertEqual(stats.forecast(self.conn, TODAY, days=0), [])

    def test_negative_window_is_rejected(self):
        with self.assertRaises(ValueError):
            stats.forecast(self.conn, TODAY, days=-1)


if __name__ == "__main__":
    unittest.main()
