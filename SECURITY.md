# Security Policy

## Supported versions

study-tracker-spaced is a small project: only the latest release on the
`main` branch receives fixes.

| Version | Supported |
| --- | --- |
| 0.1.x | Yes |
| < 0.1 | No |

## Reporting a vulnerability

Please **do not open a public issue** for a security problem.

Use the private reporting channel instead:

- GitHub → *Security* tab → **Report a vulnerability** (private advisory), or
- email the maintainer listed on the GitHub profile.

Please include:

- a description of the issue and its impact,
- steps to reproduce (a minimal script is ideal),
- the Python version and operating system you used,
- any suggested fix.

You can expect an acknowledgement within a few days and a coordinated
disclosure once a fix is ready. Credit will be given in the release notes if
you want it.

## Scope and threat model

This is a local command-line tool. It:

- runs as your user with your permissions,
- stores everything in a single SQLite file that you own
  (`~/.study-tracker/study.db` by default),
- makes **no network requests** and sends no data anywhere,
- does not execute code from imported CSV files - CSV content is only stored
  as text.

Things worth knowing:

- The database is not encrypted. If your cards are sensitive, protect the file
  with your operating system's disk encryption or store it in an encrypted
  volume.
- Imported CSV files are untrusted input: the importer validates the header and
  rejects malformed rows, but very large files can consume memory/disk.
- Keep your Python interpreter and operating system up to date; the project
  itself has no third-party dependencies to audit.
