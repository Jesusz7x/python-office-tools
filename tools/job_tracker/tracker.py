#!/usr/bin/env python3
"""Local SQLite job application tracker with validated CSV interchange."""
from __future__ import annotations

import argparse
import csv
from contextlib import closing
from datetime import date
import os
import re
import sqlite3
import sys
from pathlib import Path
from tempfile import NamedTemporaryFile
from urllib.parse import urlparse

STATUSES = ("Discovered", "To review", "Preparing", "Applied", "Interview", "Technical test", "Offer", "Rejected", "Closed", "Discarded")
FIELDS = ("company", "role", "category", "url", "discovered_date", "applied_date", "eligible_countries", "salary", "currency", "contract_type", "fit", "requirements", "status", "next_action", "follow_up_date", "notes")
SCHEMA = """CREATE TABLE IF NOT EXISTS applications (
 id INTEGER PRIMARY KEY,
 company TEXT NOT NULL,
 role TEXT NOT NULL,
 category TEXT NOT NULL DEFAULT '', url TEXT NOT NULL DEFAULT '',
 discovered_date TEXT NOT NULL DEFAULT '', applied_date TEXT NOT NULL DEFAULT '',
 eligible_countries TEXT NOT NULL DEFAULT '', salary TEXT NOT NULL DEFAULT '',
 currency TEXT NOT NULL DEFAULT '', contract_type TEXT NOT NULL DEFAULT '',
 fit TEXT NOT NULL DEFAULT '', requirements TEXT NOT NULL DEFAULT '',
 status TEXT NOT NULL DEFAULT 'Discovered', next_action TEXT NOT NULL DEFAULT '',
 follow_up_date TEXT NOT NULL DEFAULT '', notes TEXT NOT NULL DEFAULT '',
 created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
)"""


def connect(path: Path) -> sqlite3.Connection:
    path.parent.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(path)
    db.row_factory = sqlite3.Row
    db.execute(SCHEMA)
    return db


def validate_record(data: dict[str, str], *, confirm_applied: bool = False) -> dict[str, str]:
    company, role = data.get("company", "").strip(), data.get("role", "").strip()
    if not company or not role:
        raise ValueError("company and role are required")
    status = data.get("status", "Discovered").strip() or "Discovered"
    if status not in STATUSES:
        raise ValueError(f"invalid status; choose one of: {', '.join(STATUSES)}")
    if status == "Applied" and not confirm_applied:
        raise ValueError("set --confirm-applied only after the application was actually submitted")
    values = {field: data.get(field, "").strip() for field in FIELDS}
    values.update(company=company, role=role, status=status)
    for field in ("discovered_date", "applied_date", "follow_up_date"):
        value = values[field]
        if value and (not re.fullmatch(r"\d{4}-\d{2}-\d{2}", value) or not _is_date(value)):
            raise ValueError(f"{field} must be a real date in YYYY-MM-DD format")
    if values["url"]:
        parsed = urlparse(values["url"])
        if parsed.scheme not in ("http", "https") or not parsed.netloc:
            raise ValueError("url must be an absolute http(s) URL")
    if status == "Applied" and not values["applied_date"]:
        raise ValueError("applied_date is required for Applied status")
    return values


def _is_date(value: str) -> bool:
    try:
        date.fromisoformat(value)
        return True
    except ValueError:
        return False


def add(db: sqlite3.Connection, data: dict[str, str], *, commit: bool = True, confirm_applied: bool = False) -> int:
    values = validate_record(data, confirm_applied=confirm_applied)
    columns = ", ".join(FIELDS)
    marks = ", ".join("?" for _ in FIELDS)
    cur = db.execute(f"INSERT INTO applications ({columns}) VALUES ({marks})", [values[field] for field in FIELDS])
    if commit:
        db.commit()
    return int(cur.lastrowid)


def update_field(db: sqlite3.Connection, record_id: int, field: str, value: str, *, confirm_applied: bool = False) -> None:
    if field not in FIELDS:
        raise ValueError("field cannot be updated")
    value = value.strip()
    if field in ("company", "role") and not value:
        raise ValueError(f"{field} cannot be empty")
    if field == "status":
        if value not in STATUSES:
            raise ValueError(f"invalid status; choose one of: {', '.join(STATUSES)}")
        if value == "Applied" and not confirm_applied:
            raise ValueError("set --confirm-applied only after the application was actually submitted")
        if value == "Applied":
            current = db.execute("SELECT applied_date FROM applications WHERE id=?", (record_id,)).fetchone()
            if current is None:
                raise ValueError(f"no application with id {record_id}")
            if not current["applied_date"]:
                raise ValueError("set applied_date before changing status to Applied")
    if field in ("discovered_date", "applied_date", "follow_up_date") and value and (not re.fullmatch(r"\d{4}-\d{2}-\d{2}", value) or not _is_date(value)):
        raise ValueError(f"{field} must be a real date in YYYY-MM-DD format")
    if field == "url" and value:
        parsed = urlparse(value)
        if parsed.scheme not in ("http", "https") or not parsed.netloc:
            raise ValueError("url must be an absolute http(s) URL")
    cur = db.execute(f"UPDATE applications SET {field}=? WHERE id=?", (value, record_id))
    if not cur.rowcount:
        raise ValueError(f"no application with id {record_id}")
    db.commit()


def delete_record(db: sqlite3.Connection, record_id: int) -> None:
    cur = db.execute("DELETE FROM applications WHERE id=?", (record_id,))
    if not cur.rowcount:
        raise ValueError(f"no application with id {record_id}")
    db.commit()


def export_csv(db: sqlite3.Connection, destination: Path) -> None:
    destination.parent.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile(prefix=f".{destination.name}.", suffix=".tmp", dir=destination.parent, delete=False) as stream:
        temporary = Path(stream.name)
    try:
        with temporary.open("w", newline="", encoding="utf-8") as stream:
            writer = csv.DictWriter(stream, fieldnames=("id", *FIELDS))
            writer.writeheader()
            for row in db.execute(f"SELECT id, {', '.join(FIELDS)} FROM applications ORDER BY id"):
                writer.writerow(dict(row))
        os.replace(temporary, destination)
    finally:
        temporary.unlink(missing_ok=True)


def import_csv(db: sqlite3.Connection, source: Path, *, confirm_applied: bool = False) -> int:
    records = []
    try:
        with source.open(newline="", encoding="utf-8-sig") as stream:
            reader = csv.DictReader(stream, strict=True)
            if reader.fieldnames is None or not {"company", "role"}.issubset(reader.fieldnames):
                raise ValueError("CSV header must include company and role")
            if len(reader.fieldnames) != len(set(reader.fieldnames)):
                raise ValueError("CSV header contains duplicate columns")
            unknown = set(reader.fieldnames) - set(FIELDS) - {"id", "created_at"}
            if unknown:
                raise ValueError(f"CSV contains unsupported columns: {', '.join(sorted(unknown))}")
            for line, row in enumerate(reader, 2):
                try:
                    if None in row:
                        raise ValueError("row has more values than header columns")
                    if any(row.get(field) is None for field in reader.fieldnames):
                        raise ValueError("row has fewer values than header columns")
                    record = {field: row.get(field) or "" for field in FIELDS}
                    records.append(validate_record(record, confirm_applied=confirm_applied))
                except ValueError as exc:
                    raise ValueError(f"CSV row {line}: {exc}") from exc
    except (OSError, csv.Error) as exc:
        raise ValueError(f"could not read CSV: {exc}") from exc
    try:
        for record in records:
            add(db, record, commit=False, confirm_applied=confirm_applied)
        db.commit()
    except sqlite3.Error:
        db.rollback()
        raise
    return len(records)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db", type=Path, default=Path("data/applications.sqlite3"), help="local database (default: data/applications.sqlite3)")
    sub = parser.add_subparsers(dest="command", required=True)
    create = sub.add_parser("add", help="record a discovered opening or actual application")
    for field in FIELDS:
        create.add_argument("--" + field.replace("_", "-"), default="")
    create.add_argument("--confirm-applied", action="store_true", help="confirm an application was actually submitted before using status Applied")
    listing = sub.add_parser("list", help="list records")
    listing.add_argument("--status", choices=STATUSES)
    listing.add_argument("--search", default="")
    listing.add_argument("--category")
    listing.add_argument("--fit")
    listing.add_argument("--stats", action="store_true")
    update = sub.add_parser("status", help="change status by record id")
    update.add_argument("id", type=int)
    update.add_argument("value", choices=STATUSES)
    update.add_argument("--confirm-applied", action="store_true", help="confirm an application was actually submitted")
    edit = sub.add_parser("update", help="update one editable field by record id")
    edit.add_argument("id", type=int)
    edit.add_argument("field", choices=FIELDS)
    edit.add_argument("value")
    edit.add_argument("--confirm-applied", action="store_true")
    delete = sub.add_parser("delete", help="delete one record after confirmation")
    delete.add_argument("id", type=int)
    delete.add_argument("--yes", action="store_true", help="confirm permanent deletion")
    export = sub.add_parser("export", help="export records to a chosen CSV path")
    export.add_argument("path", type=Path)
    export.add_argument("--yes", action="store_true", help="confirm overwrite if the destination exists")
    imp = sub.add_parser("import", help="import CSV; requires company and role headers")
    imp.add_argument("path", type=Path)
    imp.add_argument("--confirm-applied", action="store_true", help="allow rows marked Applied only if actually submitted")
    args = parser.parse_args(argv)
    try:
        with closing(connect(args.db)) as db:
            if args.command == "add":
                data = {field: getattr(args, field) for field in FIELDS}
                print(f"Recorded #{add(db, data, confirm_applied=args.confirm_applied)} ({data['status'] or 'Discovered'}).")
            elif args.command == "status":
                update_field(db, args.id, "status", args.value, confirm_applied=args.confirm_applied)
                print(f"Updated #{args.id} to {args.value}.")
            elif args.command == "update":
                update_field(db, args.id, args.field, args.value, confirm_applied=args.confirm_applied)
                print(f"Updated #{args.id} field {args.field}.")
            elif args.command == "delete":
                if not args.yes:
                    try:
                        answer = input(f"Permanently delete application #{args.id}? [y/N] ").strip().lower()
                    except EOFError:
                        answer = ""
                    if answer not in ("y", "yes"):
                        print("No record deleted.")
                        return 0
                delete_record(db, args.id)
                print(f"Deleted #{args.id}.")
            elif args.command == "export":
                if args.path.resolve() == args.db.resolve():
                    raise ValueError("CSV export path must differ from the SQLite database")
                if args.path.exists() and not args.yes:
                    try:
                        answer = input(f"Replace existing file {args.path}? [y/N] ").strip().lower()
                    except EOFError:
                        answer = ""
                    if answer not in ("y", "yes"):
                        print("No file exported.")
                        return 0
                export_csv(db, args.path)
                print(f"Exported records to {args.path}.")
            elif args.command == "import":
                print(f"Imported {import_csv(db, args.path, confirm_applied=args.confirm_applied)} records from {args.path}.")
            else:
                clauses, params = [], []
                if args.status:
                    clauses.append("status=?")
                    params.append(args.status)
                if args.search:
                    clauses.append("(company LIKE ? OR role LIKE ? OR category LIKE ?)")
                    params.extend([f"%{args.search}%"] * 3)
                if args.category:
                    clauses.append("category = ?")
                    params.append(args.category)
                if args.fit:
                    clauses.append("fit LIKE ?")
                    params.append(f"%{args.fit}%")
                where = " WHERE " + " AND ".join(clauses) if clauses else ""
                rows = db.execute("SELECT id, company, role, category, status, fit, salary, currency, contract_type, eligible_countries, next_action, follow_up_date FROM applications" + where + " ORDER BY id DESC", params).fetchall()
                for row in rows:
                    salary = f"{row['salary']} {row['currency']}".strip() or "-"
                    print(f"#{row['id']} | {row['company']} | {row['role']} | {row['category'] or '-'} | {row['status']} | fit: {row['fit'] or '-'} | pay: {salary} | {row['contract_type'] or '-'} | eligible: {row['eligible_countries'] or '-'} | next: {row['next_action'] or '-'} | follow-up: {row['follow_up_date'] or '-'}")
                print(f"{len(rows)} record(s).")
                if args.stats:
                    print("By status:")
                    for row in db.execute("SELECT status, COUNT(*) AS total FROM applications GROUP BY status ORDER BY status"):
                        print(f"  {row['status']}: {row['total']}")
    except (OSError, sqlite3.Error, ValueError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
