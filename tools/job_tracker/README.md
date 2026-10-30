# Job Application Tracker

A local single-user command-line tracker backed by SQLite. It records a discovered opening separately from whether the user actually applied; new records default to `Discovered`.

## Run

```sh
python3 tools/job_tracker/tracker.py add --company "Example" --role "Junior QA" --category QA --url https://example.invalid/job --eligible-countries "El Salvador" --status "To review"
python3 tools/job_tracker/tracker.py list --search QA --stats
python3 tools/job_tracker/tracker.py update 1 applied_date 2026-10-30
python3 tools/job_tracker/tracker.py status 1 Applied --confirm-applied
python3 tools/job_tracker/tracker.py export /tmp/applications.csv
```

Override the database path with `--db /path/to/file.sqlite3` before the command. The default database is `data/applications.sqlite3`, ignored by Git.

`add` accepts all fields shown by `python3 tools/job_tracker/tracker.py add --help`. Dates must be valid `YYYY-MM-DD` values; non-empty links must be absolute HTTP(S) URLs. `list` supports `--status`, `--search`, `--category`, `--fit`, and `--stats`. `update ID FIELD VALUE` edits a single validated field. `delete ID` prompts for confirmation; `--yes` confirms. CSV export uses an atomic temporary file, refuses to overwrite without confirmation (`--yes`), and rejects a destination equal to the database path.

CSV import requires `company` and `role`, allows only declared tracker columns plus exported `id`/`created_at`, rejects inconsistent row widths and invalid dates/URLs, validates the entire file before inserting, and commits it as a single transaction. Imports are atomic on validation/database failure. Records marked `Applied` are rejected unless `--confirm-applied` is set; use that flag only for candidacies that were actually sent. `Applied` also requires an applied date. Export does not include internal creation timestamps.

Never put passwords, payment details, or sensitive personal notes in the database. This tool does not submit applications or contact employers.

## Tests
From repository root: `python3 -m unittest discover -s tests -v`.
