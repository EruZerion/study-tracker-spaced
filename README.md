# study-tracker-spaced

A small, dependency-free spaced-repetition study tracker for the terminal.
It stores flashcards in SQLite, schedules them with the **SM-2** algorithm and
reports retention, streaks and a seven-day forecast.

- **Language:** Python 3.10+ (standard library only - no third-party packages)
- **Storage:** a single SQLite file
- **Interface:** `argparse` CLI, runnable as `python -m study`
- **License:** MIT

## 📸 Preview

![preview](docs/preview-study-tracker-spaced.png)

Keluaran nyata dari `python -m study add`, `review --rating 5` dan `stats` (database demo sementara).

## Why

Most spaced-repetition apps are heavy web products or phone apps. This one is a
readable reference implementation: a few hundred lines of Python that you can
audit, extend, or embed in your own tooling. It is also a worked example of a
layered design - pure scheduling math, a thin storage layer, and a CLI on top -
with each layer covered by unit tests.

## Features

- Multiple **decks** with comma-separated **tags** on every card.
- **SM-2 scheduling**: ease factor, interval progression and lapse handling.
- **Due queue** that always shows the most overdue card first.
- **Statistics**: cards due today, retention rate, review streak and a
  seven-day workload forecast.
- **CSV import/export** with strict header validation.
- **SQLite migrations** driven by `PRAGMA user_version` - the schema upgrades
  itself when you open an older database file.
- **Injectable clock**: every scheduling and stats function takes the current
  time as an argument, so tests never sleep.
- All timestamps are stored in **UTC** in a fixed ISO-8601 format.

## Install

Requirements: Python 3.10 or newer. Nothing else - there is no `pip install`.

```bash
git clone https://github.com/EruZerion/study-tracker-spaced.git
cd study-tracker-spaced

# optional: use a virtual environment
python -m venv .venv
source .venv/bin/activate      # Windows: .venv\Scripts\activate

python -m study --help
```

The database defaults to `~/.study-tracker/study.db`. Override it per command
with `--db PATH` or globally with the `STUDY_TRACKER_DB` environment variable.

## Quick start

```bash
# 1. create the database
python -m study init

# 2. add a few cards
python -m study add "What does SM-2 stand for?" "SuperMemo algorithm 2" \
    --deck learning --tags sm2,algorithm
python -m study add "What is the ease factor floor?" "1.3" --deck learning --tags sm2

# 3. see what is waiting
python -m study next
python -m study list

# 4. review and grade yourself (0-5, q to quit)
python -m study review

# 5. non-interactive review - handy for scripts and tests
python -m study review --rating 5 --limit 1

# 6. how is it going?
python -m study stats
```

Example `stats` output:

```
Cards:       2
Due today:   0
Reviews:     2
Retention:   50.0%
Streak:      1 day(s)
Forecast (7 days):
  2026-12-21    0
  2026-12-22    2  ####################
  2026-12-23    0
```

## CLI reference

| Command | Arguments | Description |
| --- | --- | --- |
| `init` | - | Create the database file and apply migrations. |
| `add` | `FRONT BACK [--deck NAME] [--tags a,b]` | Add a card to a deck (the deck is created on demand). |
| `list` | `[--deck NAME]` | List cards with deck, tags and id. |
| `review` | `[--deck NAME] [--limit N] [--rating 0-5]` | Review due cards. Without `--rating` it prompts interactively. |
| `next` | `[--deck NAME]` | Show the next due card, or when the next review is scheduled. |
| `stats` | `[--deck NAME]` | Cards due today, retention, streak and a 7-day forecast. |
| `import` | `FILE [--deck NAME]` | Import cards from CSV into a deck. |
| `export` | `FILE [--deck NAME]` | Export cards (all decks by default) to CSV. |

Global options: `--db PATH` (database file) and `--version`.

### CSV format

```csv
front,back,tags
What is 2+2?,4,math
Capital of France?,Paris,geography
```

`front` and `back` are required, `tags` is optional. Column order does not
matter, names are case-insensitive, and any unknown column is rejected with a
clear error message.

## How SM-2 works

Each card keeps three numbers: an **ease factor** `EF` (default `2.5`), an
**interval** in days, and a **repetition** counter.

After a review you grade the card from `0` (blackout) to `5` (perfect recall).
The ease factor is adjusted by

```
EF' = EF + (0.1 - (5 - q) * (0.08 + (5 - q) * 0.02))
```

and clamped so it never drops below `1.3`. A rating of `3` or more counts as a
pass and the interval grows following the classic schedule:

```
repetition 0  ->  interval = 1 day
repetition 1  ->  interval = 6 days
repetition n  ->  interval = round(interval * EF)
```

A rating below `3` is a lapse: the repetition counter resets to `0`, the
interval goes back to `1` day, and the card is shown again tomorrow. The next
review date is simply `now + interval` days.

With four perfect ratings the intervals are `1, 6, 16, 45` days - this exact
sequence is asserted in `tests/test_sm2.py`.

## Database schema

One SQLite file, three tables, migrated with `PRAGMA user_version`.

**decks**

| Column | Type | Notes |
| --- | --- | --- |
| `id` | INTEGER | Primary key. |
| `name` | TEXT | Unique deck name. |
| `created_at` | TEXT | ISO-8601 UTC timestamp. |

**cards**

| Column | Type | Notes |
| --- | --- | --- |
| `id` | INTEGER | Primary key. |
| `deck_id` | INTEGER | References `decks(id)`, `ON DELETE CASCADE`. |
| `front` | TEXT | Question / prompt. |
| `back` | TEXT | Answer. |
| `tags` | TEXT | Comma-separated tags (default `''`). |
| `created_at` | TEXT | ISO-8601 UTC timestamp. |

**reviews**

| Column | Type | Notes |
| --- | --- | --- |
| `id` | INTEGER | Primary key. |
| `card_id` | INTEGER | References `cards(id)`, `ON DELETE CASCADE`. |
| `rating` | INTEGER | `0`-`5` (enforced by a `CHECK` constraint). |
| `ease` | REAL | Ease factor after this review. |
| `interval_days` | INTEGER | Interval assigned by SM-2. |
| `repetitions` | INTEGER | Consecutive successful repetitions. |
| `due_at` | TEXT | Next review time (ISO-8601 UTC). |
| `reviewed_at` | TEXT | When the review happened (ISO-8601 UTC). |

The current state of a card is its **latest review row**; a card with no
reviews is due immediately. Indexes on `reviews(card_id, reviewed_at DESC)` and
`reviews(due_at)` keep the due queue fast.

## Project layout

```
study-tracker-spaced/
├── study/
│   ├── __init__.py      package metadata
│   ├── __main__.py      `python -m study` entry point
│   ├── cli.py           argparse commands
│   ├── db.py            SQLite schema, migrations, data access
│   ├── io_csv.py        CSV import/export + header validation
│   ├── scheduler.py     due-card queries, review scheduling
│   ├── sm2.py           pure SM-2 math (no I/O)
│   └── stats.py         retention, streak, forecast
├── tests/
│   ├── test_cli.py      subprocess smoke tests
│   ├── test_db.py       schema, migrations, context manager
│   ├── test_io_csv.py   CSV roundtrip and header validation
│   ├── test_scheduler.py due query + fake clock
│   ├── test_sm2.py      known sequence, ease floor, lapses
│   └── test_stats.py    statistics math
├── CONTRIBUTING.md
├── CODE_OF_CONDUCT.md
├── LICENSE
├── README.md
└── SECURITY.md
```

## Testing

The test suite uses the standard library's `unittest` and temporary SQLite
databases - no fixtures to install, no network access.

```bash
python -m unittest discover -s tests -v
```

Run a single module:

```bash
python -m unittest tests.test_sm2 -v
```

The CLI tests spawn `python -m study` as a subprocess with a temporary
`STUDY_TRACKER_DB` and `HOME`, so your real database is never touched.

## Roadmap

- [ ] `study edit` / `study delete` commands for cards and decks.
- [ ] Leech detection (a card that keeps lapsing gets suspended).
- [ ] Anki-style `.apkg` import.
- [ ] Configurable daily review limit and a `study review --new` mode.
- [ ] Optional TUI browser (still stdlib only, via `curses` on POSIX).
- [ ] Packaging as an installable console script.

Contributions are welcome - see [CONTRIBUTING.md](CONTRIBUTING.md).

## License

MIT - see [LICENSE](LICENSE). Copyright (c) 2026 EruZerion.
