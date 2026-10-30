#!/usr/bin/env python3
"""Compare and reconcile two CSV lists by a unique key without changing inputs."""
from __future__ import annotations

import argparse
import csv
import json
import os
from pathlib import Path
import sys
from tempfile import NamedTemporaryFile
from typing import Any


def read_rows(path: Path) -> tuple[list[str], list[dict[str, str]]]:
    last_error = None
    for encoding in ("utf-8-sig", "cp1252", "latin-1"):
        try:
            with path.open("r", encoding=encoding, newline="") as stream:
                reader = csv.DictReader(stream, strict=True)
                if not reader.fieldnames:
                    raise ValueError(f"{path}: CSV header is missing")
                fields = [field.strip() for field in reader.fieldnames]
                if any(not field for field in fields) or len(set(fields)) != len(fields):
                    raise ValueError(f"{path}: headers must be non-empty and unique after trimming")
                rows = []
                for line, row in enumerate(reader, 2):
                    if None in row or any(row.get(original) is None for original in reader.fieldnames):
                        raise ValueError(f"{path}: row {line} has a different number of fields than the header")
                    rows.append({field: (row[original] or "").strip() for field, original in zip(fields, reader.fieldnames)})
                return fields, rows
        except UnicodeDecodeError as exc:
            last_error = exc
        except (csv.Error, OSError) as exc:
            raise ValueError(f"could not read {path}: {exc}") from exc
    raise ValueError(f"could not decode {path}: {last_error}")


def index_by_key(rows: list[dict[str, str]], key: str, source: Path) -> dict[str, dict[str, str]]:
    result = {}
    for line, row in enumerate(rows, 2):
        value = row.get(key, "")
        if not value:
            raise ValueError(f"{source}: empty key {key!r} on row {line}")
        if value in result:
            raise ValueError(f"{source}: duplicate key {value!r} on row {line}")
        result[value] = row
    return result


def reconcile(left_path: Path, right_path: Path, key: str) -> dict[str, Any]:
    left_fields, left_rows = read_rows(left_path)
    right_fields, right_rows = read_rows(right_path)
    if key not in left_fields or key not in right_fields:
        raise ValueError(f"key column {key!r} must exist in both files")
    left = index_by_key(left_rows, key, left_path)
    right = index_by_key(right_rows, key, right_path)
    common_fields = [field for field in left_fields if field in right_fields and field != key]
    matched_keys = sorted(left.keys() & right.keys())
    left_only_keys = sorted(left.keys() - right.keys())
    right_only_keys = sorted(right.keys() - left.keys())
    matched = []
    for identifier in matched_keys:
        changed = [field for field in common_fields if left[identifier][field] != right[identifier][field]]
        record = {key: identifier, "changed_fields": ";".join(changed)}
        record.update({f"left__{field}": left[identifier][field] for field in left_fields if field != key})
        record.update({f"right__{field}": right[identifier][field] for field in right_fields if field != key})
        matched.append(record)
    summary = {
        "left_file": left_path.name,
        "right_file": right_path.name,
        "key": key,
        "left_records": len(left),
        "right_records": len(right),
        "matched_keys": len(matched_keys),
        "left_only_keys": len(left_only_keys),
        "right_only_keys": len(right_only_keys),
        "matched_rows_with_changes": sum(bool(row["changed_fields"]) for row in matched),
        "left_only_columns": [field for field in left_fields if field not in right_fields],
        "right_only_columns": [field for field in right_fields if field not in left_fields],
    }
    return {"summary": summary, "matched": matched, "left_only": [left[k] for k in left_only_keys], "right_only": [right[k] for k in right_only_keys], "left_fields": left_fields, "right_fields": right_fields}


def write_csv(path: Path, fields: list[str], rows: list[dict[str, str]]) -> None:
    with NamedTemporaryFile(prefix=f".{path.name}.", suffix=".tmp", dir=path.parent, delete=False, mode="w", encoding="utf-8", newline="") as stream:
        temporary = Path(stream.name)
        writer = csv.DictWriter(stream, fieldnames=fields, extrasaction="raise")
        writer.writeheader()
        writer.writerows(rows)
    try:
        os.replace(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)


def write_text(path: Path, content: str) -> None:
    with NamedTemporaryFile(prefix=f".{path.name}.", suffix=".tmp", dir=path.parent, delete=False, mode="w", encoding="utf-8") as stream:
        temporary = Path(stream.name)
        stream.write(content)
    try:
        os.replace(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("left", type=Path)
    parser.add_argument("right", type=Path)
    parser.add_argument("--key", required=True)
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument("--yes", action="store_true", help="confirm replacement of any result files already present")
    args = parser.parse_args(argv)
    try:
        if args.left.resolve() == args.right.resolve():
            raise ValueError("choose two different input files")
        if args.output_dir.resolve() in (args.left.resolve(), args.right.resolve()):
            raise ValueError("output directory must differ from both input files")
        result = reconcile(args.left, args.right, args.key)
        summary = result["summary"]
        print(json.dumps(summary, indent=2, ensure_ascii=False))
        names = ("matched.csv", "left_only.csv", "right_only.csv", "summary.json")
        destinations = [args.output_dir / name for name in names]
        if {path.resolve() for path in destinations} & {args.left.resolve(), args.right.resolve()}:
            raise ValueError("result file paths must not replace either input CSV")
        existing = [args.output_dir / name for name in names if (args.output_dir / name).exists()]
        if existing and not args.yes:
            try:
                answer = input(f"Replace existing result file(s) in {args.output_dir}? [y/N] ").strip().lower()
            except EOFError:
                answer = ""
            if answer not in ("y", "yes"):
                print("No result files written.")
                return 0
        args.output_dir.mkdir(parents=True, exist_ok=True)
        matched_fields = [args.key, "changed_fields", *[f"left__{field}" for field in result["left_fields"] if field != args.key], *[f"right__{field}" for field in result["right_fields"] if field != args.key]]
        write_csv(args.output_dir / names[0], matched_fields, result["matched"])
        write_csv(args.output_dir / names[1], result["left_fields"], result["left_only"])
        write_csv(args.output_dir / names[2], result["right_fields"], result["right_only"])
        write_text(args.output_dir / names[3], json.dumps(summary, indent=2, ensure_ascii=False) + "\n")
        print(f"Wrote matched, unmatched, and summary outputs to {args.output_dir}.")
        return 0
    except (OSError, csv.Error, ValueError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
