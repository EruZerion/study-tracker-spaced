# Contributing

Thanks for taking a look at study-tracker-spaced. Bug reports, documentation
fixes and small, focused features are all welcome.

## Getting started

```bash
git clone https://github.com/EruZerion/study-tracker-spaced.git
cd study-tracker-spaced
python -m venv .venv
source .venv/bin/activate      # Windows: .venv\Scripts\activate
python -m unittest discover -s tests -v
```

There is nothing to install: the project targets Python 3.10+ and uses the
standard library only.

## Ground rules

- **Standard library only.** A pull request that adds a runtime dependency
  needs a very good reason and will be discussed first.
- **Keep the layers separate.** `sm2.py` stays pure (no I/O, no database),
  storage lives in `db.py`, orchestration in `scheduler.py`/`stats.py`, and the
  CLI only parses arguments and prints.
- **Inject the clock.** Never call `datetime.now()` inside scheduling or
  statistics code - take the time as an argument so tests stay deterministic.
- **Write tests.** New behaviour needs a unit test; bug fixes should come with
  a test that fails before the fix.
- **No personal data.** Never commit a real database, real deck content or
  credentials. Example data must be clearly fictional.

## Workflow

1. Open an issue (or comment on an existing one) describing what you want to
   change.
2. Fork the repository and create a branch: `git checkout -b fix/due-queue-order`.
3. Make the change, run the full test suite, and keep the diff focused.
4. Commit with a clear message, e.g. `fix: order due queue by due_at`.
5. Open a pull request that references the issue and describes the behaviour
   before and after.

## Style

- PEP 8, four-space indentation, line length around 100 characters.
- Type hints on public functions.
- Docstrings in the imperative mood ("Return the next state.").
- Prefer small functions with names that say what they do.

## Checklist before opening a pull request

- [ ] `python -m unittest discover -s tests -v` passes.
- [ ] New code has tests.
- [ ] Documentation (README tables, docstrings) is updated.
- [ ] No database files, secrets or personal data are included.

## Reporting a security issue

Please do not open a public issue - see [SECURITY.md](SECURITY.md).
