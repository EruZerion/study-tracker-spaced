"""Unit tests for the pure SM-2 implementation."""

from __future__ import annotations

import unittest
from dataclasses import FrozenInstanceError

from study.sm2 import (
    DEFAULT_EASE,
    MIN_EASE,
    CardState,
    ease_delta,
    next_state,
)


class CardStateTests(unittest.TestCase):
    def test_default_state(self):
        state = CardState()
        self.assertEqual(state.ease, DEFAULT_EASE)
        self.assertEqual(state.interval_days, 0)
        self.assertEqual(state.repetitions, 0)

    def test_state_is_immutable(self):
        state = CardState()
        with self.assertRaises(FrozenInstanceError):
            state.ease = 3.0  # type: ignore[misc]


class KnownSequenceTests(unittest.TestCase):
    def test_repeated_perfect_ratings_follow_known_sequence(self):
        """Rating 5 four times must yield intervals 1, 6, 16, 45."""

        state = CardState()
        intervals = []
        for _ in range(4):
            state = next_state(state, 5)
            intervals.append(state.interval_days)

        self.assertEqual(intervals, [1, 6, 16, 45])
        self.assertEqual(state.repetitions, 4)
        self.assertAlmostEqual(state.ease, 2.9)

    def test_interval_uses_the_ease_factor_before_this_review(self):
        """The third interval is 6 * 2.7 (ease after two perfect reviews)."""

        state = next_state(next_state(CardState(), 5), 5)
        self.assertAlmostEqual(state.ease, 2.7)
        third = next_state(state, 5)
        self.assertEqual(third.interval_days, round(6 * 2.7))


class EaseFactorTests(unittest.TestCase):
    def test_ease_never_drops_below_the_floor(self):
        state = CardState()
        for _ in range(20):
            state = next_state(state, 0)
        self.assertEqual(state.ease, MIN_EASE)

    def test_ease_floor_is_enforced_from_a_low_starting_point(self):
        state = CardState(ease=1.4)
        state = next_state(state, 1)
        self.assertEqual(state.ease, MIN_EASE)

    def test_rating_four_keeps_the_ease_factor(self):
        state = next_state(CardState(), 4)
        self.assertAlmostEqual(state.ease, DEFAULT_EASE)

    def test_ease_delta_matches_the_sm2_formula(self):
        self.assertAlmostEqual(ease_delta(5), 0.1)
        self.assertAlmostEqual(ease_delta(4), 0.0)
        self.assertAlmostEqual(ease_delta(3), -0.14)
        self.assertAlmostEqual(ease_delta(2), -0.32)
        self.assertAlmostEqual(ease_delta(1), -0.54)
        self.assertAlmostEqual(ease_delta(0), -0.8)

    def test_invalid_rating_for_ease_delta(self):
        with self.assertRaises(ValueError):
            ease_delta(6)


class LapseTests(unittest.TestCase):
    def test_failure_resets_repetitions_and_interval(self):
        state = CardState()
        for _ in range(3):
            state = next_state(state, 5)
        self.assertEqual(state.repetitions, 3)
        self.assertEqual(state.interval_days, 16)

        failed = next_state(state, 2)
        self.assertEqual(failed.repetitions, 0)
        self.assertEqual(failed.interval_days, 1)
        self.assertLess(failed.ease, state.ease)

    def test_rating_three_counts_as_a_pass(self):
        state = next_state(next_state(CardState(), 3), 3)
        self.assertEqual(state.repetitions, 2)
        self.assertEqual(state.interval_days, 6)

    def test_card_relearns_from_scratch_after_a_lapse(self):
        state = CardState()
        for _ in range(3):
            state = next_state(state, 5)
        state = next_state(state, 0)
        first = next_state(state, 5)
        second = next_state(first, 5)
        self.assertEqual(first.interval_days, 1)
        self.assertEqual(second.interval_days, 6)


class ValidationTests(unittest.TestCase):
    def test_rating_out_of_range_raises(self):
        for rating in (-1, 6, 42):
            with self.subTest(rating=rating):
                with self.assertRaises(ValueError):
                    next_state(CardState(), rating)

    def test_non_integer_rating_raises(self):
        with self.assertRaises(TypeError):
            next_state(CardState(), "5")  # type: ignore[arg-type]
        with self.assertRaises(TypeError):
            next_state(CardState(), True)  # type: ignore[arg-type]


if __name__ == "__main__":
    unittest.main()
