"""Pure SM-2 spaced-repetition scheduling.

This module contains no I/O and no database code: it maps a card state plus a
rating to the next card state. That makes the algorithm trivial to unit test.

SM-2 in one paragraph
---------------------
Every card keeps an *ease factor* (``EF``), an *interval* in days and a
*repetition* counter. After a review the ease factor is nudged by a value that
depends on the rating (0-5), and clamped to a floor of 1.3. A rating of 3 or
more is a pass: the interval grows 1 -> 6 -> ``interval * EF``. A rating below
3 is a lapse: the repetition counter resets to zero and the card is scheduled
one day out so it comes back soon.
"""

from __future__ import annotations

from dataclasses import dataclass

MIN_EASE = 1.3
DEFAULT_EASE = 2.5
MIN_RATING = 0
MAX_RATING = 5
PASSING_RATING = 3

#: Interval (in days) used for the first and second successful repetition.
FIRST_INTERVAL = 1
SECOND_INTERVAL = 6


@dataclass(frozen=True)
class CardState:
    """Immutable scheduling state of a single card."""

    ease: float = DEFAULT_EASE
    interval_days: int = 0
    repetitions: int = 0


def ease_delta(rating: int) -> float:
    """Return the SM-2 ease adjustment for ``rating`` (0-5).

    ``EF' = EF + (0.1 - (5 - q) * (0.08 + (5 - q) * 0.02))``
    """

    if not MIN_RATING <= rating <= MAX_RATING:
        raise ValueError(f"rating must be between {MIN_RATING} and {MAX_RATING}, got {rating!r}")
    difference = MAX_RATING - rating
    return 0.1 - difference * (0.08 + difference * 0.02)


def next_state(state: CardState, rating: int) -> CardState:
    """Apply one review with ``rating`` to ``state`` and return the next state.

    The interval is computed with the ease factor *before* this review's ease
    update, which is the classic SM-2 formulation:

    * ``repetitions == 0`` -> 1 day
    * ``repetitions == 1`` -> 6 days
    * otherwise           -> ``round(previous_interval * ease)``
    """

    if isinstance(rating, bool) or not isinstance(rating, int):
        raise TypeError("rating must be an int between 0 and 5")
    if not MIN_RATING <= rating <= MAX_RATING:
        raise ValueError(f"rating must be between {MIN_RATING} and {MAX_RATING}, got {rating!r}")

    if rating < PASSING_RATING:
        interval = FIRST_INTERVAL
        repetitions = 0
    else:
        if state.repetitions == 0:
            interval = FIRST_INTERVAL
        elif state.repetitions == 1:
            interval = SECOND_INTERVAL
        else:
            interval = max(FIRST_INTERVAL, round(state.interval_days * state.ease))
        repetitions = state.repetitions + 1

    ease = max(MIN_EASE, round(state.ease + ease_delta(rating), 4))
    return CardState(ease=ease, interval_days=interval, repetitions=repetitions)
