"""Command line interface for study-tracker-spaced."""

from __future__ import annotations

import argparse
import sqlite3
import sys
from datetime import date, datetime
from pathlib import Path

from . import __version__, db, io_csv, scheduler, stats
from .sm2 import MAX_RATING, MIN_RATING

DEFAULT_DECK = "default"


# --------------------------------------------------------------------------- #
# Helpers
# --------------------------------------------------------------------------- #
def _resolve_db_path(args: argparse.Namespace) -> Path:
    return Path(args.db).expanduser() if args.db else db.default_db_path()


def _today(now: datetime) -> date:
    """Local calendar date for a given instant (used for day-based stats)."""

    return now.astimezone().date()


def _format_card(row: sqlite3.Row, *, show_deck: bool = True) -> str:
    deck = f"[{row['deck']}] " if show_deck else ""
    tags = f"  (tags: {row['tags']})" if row["tags"] else ""
    return f"#{row['id']:>4} {deck}{row['front']}  ->  {row['back']}{tags}"


def _print_forecast(entries: list[tuple[date, int]]) -> None:
    if not entries:
        return
    peak = max(count for _, count in entries) or 1
    for day, count in entries:
        bar = "#" * round(count / peak * 20) if count else ""
        print(f"  {day.isoformat()}  {count:>3}  {bar}")


def _read_rating(prompt: str) -> int | None:
    """Ask for a rating; return ``None`` when the user wants to stop."""

    while True:
        raw = input(prompt).strip().lower()
        if raw in {"q", "quit", "exit"}:
            return None
        try:
            rating = int(raw)
        except ValueError:
            print(f"  ! please enter a number between {MIN_RATING} and {MAX_RATING}, or 'q' to quit")
            continue
        if not MIN_RATING <= rating <= MAX_RATING:
            print(f"  ! rating must be between {MIN_RATING} and {MAX_RATING}")
            continue
        return rating


# --------------------------------------------------------------------------- #
# Commands
# --------------------------------------------------------------------------- #
def _cmd_init(args: argparse.Namespace) -> int:
    path = db.init_db(_resolve_db_path(args))
    print(f"Initialised database at {path}")
    return 0


def _cmd_add(args: argparse.Namespace) -> int:
    with db.open_db(_resolve_db_path(args)) as conn:
        card_id = db.add_card(conn, args.front, args.back, deck=args.deck, tags=args.tags)
    print(f"Added card #{card_id} to deck '{args.deck}'")
    return 0


def _cmd_list(args: argparse.Namespace) -> int:
    with db.open_db(_resolve_db_path(args)) as conn:
        rows = db.list_cards(conn, deck=args.deck)
    if not rows:
        print("No cards yet. Add one with: study add \"front\" \"back\"")
        return 0
    for row in rows:
        print(_format_card(row, show_deck=args.deck is None))
    print(f"\n{len(rows)} card(s)")
    return 0


def _cmd_next(args: argparse.Namespace) -> int:
    now = db.utc_now()
    with db.open_db(_resolve_db_path(args)) as conn:
        rows = scheduler.due_cards(conn, now, deck=args.deck, limit=1)
        if rows:
            print(_format_card(rows[0]))
            return 0
        upcoming = scheduler.next_review_at(conn, now)
    if upcoming is None:
        print("Nothing scheduled: no cards yet, or no card has been reviewed.")
    else:
        print(f"Nothing due right now. Next review at {db.to_iso(upcoming)}")
    return 0


def _cmd_review(args: argparse.Namespace) -> int:
    now = db.utc_now()
    limit = args.limit
    if limit is None and args.rating is not None:
        limit = 1

    with db.open_db(_resolve_db_path(args)) as conn:
        cards = scheduler.due_cards(conn, now, deck=args.deck, limit=limit)
        if not cards:
            print("No cards due for review.")
            return 0

        reviewed = 0
        for card in cards:
            print()
            print(f"#{card['id']} [{card['deck']}]")
            print(f"  Q: {card['front']}")
            if args.rating is None:
                if sys.stdin.isatty():
                    input("  (press Enter to reveal the answer) ")
                print(f"  A: {card['back']}")
                rating = _read_rating(f"  rating {MIN_RATING}-{MAX_RATING} (q to quit): ")
                if rating is None:
                    break
            else:
                rating = args.rating
                print(f"  A: {card['back']}")

            outcome = scheduler.schedule_card(conn, card["id"], rating, now)
            reviewed += 1
            print(
                f"  -> next review in {outcome.state.interval_days} day(s) "
                f"(ease {outcome.state.ease:.2f}, repetitions {outcome.state.repetitions})"
            )
    print(f"\nReviewed {reviewed} card(s).")
    return 0


def _cmd_stats(args: argparse.Namespace) -> int:
    now = db.utc_now()
    today = _today(now)
    with db.open_db(_resolve_db_path(args)) as conn:
        total = db.card_count(conn, deck=args.deck)
        due = stats.cards_due_today(conn, today, deck=args.deck)
        reviews = stats.total_reviews(conn)
        retention = stats.retention_rate(conn)
        streak = stats.streak(conn, today)
        forecast = stats.forecast(conn, today, days=7)

    print(f"Cards:       {total}" + (f"  (deck: {args.deck})" if args.deck else ""))
    print(f"Due today:   {due}")
    print(f"Reviews:     {reviews}")
    print(f"Retention:   {'n/a' if retention is None else f'{retention * 100:.1f}%'}")
    print(f"Streak:      {streak} day(s)")
    print("Forecast (7 days):")
    _print_forecast(forecast)
    return 0


def _cmd_import(args: argparse.Namespace) -> int:
    with db.open_db(_resolve_db_path(args)) as conn:
        count = io_csv.import_cards(conn, args.file, deck=args.deck)
    print(f"Imported {count} card(s) into deck '{args.deck}'")
    return 0


def _cmd_export(args: argparse.Namespace) -> int:
    with db.open_db(_resolve_db_path(args)) as conn:
        count = io_csv.export_cards(conn, args.file, deck=args.deck)
    target = f"deck '{args.deck}'" if args.deck else "all decks"
    print(f"Exported {count} card(s) from {target} to {args.file}")
    return 0


# --------------------------------------------------------------------------- #
# Parser
# --------------------------------------------------------------------------- #
def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="study",
        description="Spaced-repetition study tracker (SM-2 + SQLite).",
    )
    parser.add_argument(
        "--db",
        metavar="PATH",
        help=f"database file (default: ${db.DB_ENV_VAR} or ~/{db.DEFAULT_DB_DIR}/{db.DEFAULT_DB_NAME})",
    )
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")

    sub = parser.add_subparsers(dest="command", metavar="COMMAND")

    p = sub.add_parser("init", help="create the database")
    p.set_defaults(func=_cmd_init)

    p = sub.add_parser("add", help="add a card")
    p.add_argument("front", help="question / prompt")
    p.add_argument("back", help="answer")
    p.add_argument("--deck", default=DEFAULT_DECK, help=f"deck name (default: {DEFAULT_DECK})")
    p.add_argument("--tags", default="", help="comma separated tags")
    p.set_defaults(func=_cmd_add)

    p = sub.add_parser("list", help="list cards")
    p.add_argument("--deck", default=None, help="only this deck")
    p.set_defaults(func=_cmd_list)

    p = sub.add_parser("review", help="review due cards")
    p.add_argument("--deck", default=None, help="only this deck")
    p.add_argument("--limit", type=int, default=None, help="review at most N cards")
    p.add_argument(
        "--rating",
        type=int,
        choices=range(MIN_RATING, MAX_RATING + 1),
        default=None,
        help="non-interactive rating 0-5 (reviews one card unless --limit is given)",
    )
    p.set_defaults(func=_cmd_review)

    p = sub.add_parser("next", help="show the next due card")
    p.add_argument("--deck", default=None, help="only this deck")
    p.set_defaults(func=_cmd_next)

    p = sub.add_parser("stats", help="show statistics")
    p.add_argument("--deck", default=None, help="only this deck")
    p.set_defaults(func=_cmd_stats)

    p = sub.add_parser("import", help="import cards from CSV")
    p.add_argument("file", help="CSV file with a front,back[,tags] header")
    p.add_argument("--deck", default=DEFAULT_DECK, help=f"target deck (default: {DEFAULT_DECK})")
    p.set_defaults(func=_cmd_import)

    p = sub.add_parser("export", help="export cards to CSV")
    p.add_argument("file", help="destination CSV file")
    p.add_argument("--deck", default=None, help="only this deck")
    p.set_defaults(func=_cmd_export)

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if not getattr(args, "command", None):
        parser.print_help()
        return 0
    try:
        return int(args.func(args))
    except (io_csv.CsvFormatError, FileNotFoundError, LookupError, ValueError, sqlite3.Error) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    except (KeyboardInterrupt, EOFError):
        print("\naborted", file=sys.stderr)
        return 130


if __name__ == "__main__":  # pragma: no cover - exercised through __main__
    raise SystemExit(main())
