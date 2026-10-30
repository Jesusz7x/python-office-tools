#!/usr/bin/env python3
"""Inspect and clean a CSV without changing the source file."""
from __future__ import annotations

import argparse
import csv
from datetime import date
import json
import math
import os
import re
import sys
from collections import Counter
from pathlib import Path
from tempfile import NamedTemporaryFile
from typing import Any


def read_csv(path: Path) -> tuple[list[str], list[dict[str, str]], str]:
    """Read common CSV encodings, rejecting malformed or headerless inputs."""
    last_error: Exception | None = None
    for encoding in ("utf-8-sig", "cp1252", "latin-1"):
        try:
            with path.open("r", encoding=encoding, newline="") as stream:
                reader = csv.DictReader(stream, strict=True)
                if not reader.fieldnames:
                    raise ValueError("CSV has no header row")
                headers = [str(name).strip() for name in reader.fieldnames]
                if any(not header for header in headers):
                    raise ValueError("CSV contains an empty column name")
                if len(set(headers)) != len(headers):
                    raise ValueError("CSV contains duplicate column names after trimming")
                rows = []
                for line, row in enumerate(reader, start=2):
                    if None in row:
                        raise ValueError(f"row {line} has more fields than the header")
                    rows.append({header: (row.get(original) or "") for header, original in zip(headers, reader.fieldnames)})
                return headers, rows, encoding
        except UnicodeDecodeError as exc:
            last_error = exc
            continue
        except (csv.Error, OSError, ValueError) as exc:
            raise ValueError(f"could not read {path}: {exc}") from exc
    raise ValueError(f"could not decode {path}: {last_error}")


def analyze(headers: list[str], rows: list[dict[str, str]], schema: dict[str, Any] | None = None) -> tuple[list[dict[str, str]], dict[str, Any]]:
    cleaned: list[dict[str, str]] = []
    seen: set[tuple[str, ...]] = set()
    duplicates = 0
    whitespace_cells = 0
    missing = Counter()
    for row in rows:
        normalized = {}
        for name in headers:
            raw = row.get(name, "")
            value = raw.strip()
            whitespace_cells += raw != value
            normalized[name] = value
            if not value:
                missing[name] += 1
        key = tuple(normalized[name] for name in headers)
        if key in seen:
            duplicates += 1
            continue
        seen.add(key)
        cleaned.append(normalized)
    if schema is not None and not isinstance(schema, dict):
        raise ValueError("schema must be a JSON object")
    config = (schema or {}).get("columns", {})
    if not isinstance(config, dict) or any(not isinstance(rules, dict) for rules in config.values()):
        raise ValueError("schema 'columns' must map column names to rule objects")
    unknown = set(config) - set(headers)
    if unknown:
        raise ValueError(f"schema refers to unknown columns: {', '.join(sorted(unknown))}")
    supported = ("text", "identifier", "email", "number", "integer", "date")
    for column, rules in config.items():
        if rules.get("type", "text") not in supported:
            raise ValueError(f"unsupported type {rules.get('type')!r} for column {column!r}")
        if "pattern" in rules:
            if not isinstance(rules["pattern"], str):
                raise ValueError(f"schema pattern for {column!r} must be a string")
            try:
                re.compile(rules["pattern"])
            except re.error as exc:
                raise ValueError(f"invalid schema pattern for {column!r}: {exc}") from exc
        if rules.get("type") == "identifier" and "pattern" not in rules:
            raise ValueError(f"identifier column {column!r} requires an explicit pattern")
        for bound in ("min", "max"):
            if bound in rules and (rules.get("type") not in ("number", "integer") or not isinstance(rules[bound], (int, float)) or isinstance(rules[bound], bool) or not math.isfinite(rules[bound])):
                raise ValueError(f"schema {bound} for {column!r} must be numeric and used with number/integer")
        if "min" in rules and "max" in rules and rules["min"] > rules["max"]:
            raise ValueError(f"schema min cannot exceed max for {column!r}")
        if "required" in rules and not isinstance(rules["required"], bool):
            raise ValueError(f"schema required flag for {column!r} must be true or false")
        if "outliers" in rules and not isinstance(rules["outliers"], bool):
            raise ValueError(f"schema outliers flag for {column!r} must be true or false")
    errors: dict[str, list[dict[str, Any]]] = {column: [] for column in config}
    numeric: dict[str, list[tuple[int, float]]] = {}
    for row_number, row in enumerate(cleaned, start=2):
        for column, rules in config.items():
            value = row[column]
            kind = rules.get("type", "text")
            problem = None
            if not value and rules.get("required"):
                problem = "required value is missing"
            elif value and kind == "identifier" and (not rules.get("pattern") or not re.fullmatch(rules["pattern"], value)):
                problem = "identifier does not match required pattern"
            elif value and kind == "email" and not re.fullmatch(r"[^\s@]+@[^\s@]+\.[^\s@]+", value):
                problem = "invalid email syntax"
            elif value and kind in ("number", "integer"):
                try:
                    number = float(value)
                    if not math.isfinite(number) or (kind == "integer" and not number.is_integer()):
                        raise ValueError
                    numeric.setdefault(column, []).append((row_number, number))
                    if "min" in rules and number < rules["min"]:
                        problem = f"value below minimum {rules['min']}"
                    elif "max" in rules and number > rules["max"]:
                        problem = f"value above maximum {rules['max']}"
                except ValueError:
                    problem = f"invalid {kind}"
            elif value and kind == "date":
                try:
                    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", value):
                        raise ValueError
                    date.fromisoformat(value)
                except ValueError:
                    problem = "invalid date (expected ISO 8601 YYYY-MM-DD)"
            if problem:
                errors[column].append({"row": row_number, "message": problem})
    outliers: dict[str, list[dict[str, Any]]] = {}
    for column, samples in numeric.items():
        if not config[column].get("outliers") or len(samples) < 4:
            continue
        values = sorted(value for _, value in samples)
        midpoint = len(values) // 2
        lower, upper = values[:midpoint], values[(midpoint if len(values) % 2 == 0 else midpoint + 1):]
        q1 = lower[len(lower) // 2] if len(lower) % 2 else (lower[len(lower)//2 - 1] + lower[len(lower)//2]) / 2
        q3 = upper[len(upper) // 2] if len(upper) % 2 else (upper[len(upper)//2 - 1] + upper[len(upper)//2]) / 2
        spread = q3 - q1
        outliers[column] = [{"row": row, "value": value} for row, value in samples if value < q1 - 1.5 * spread or value > q3 + 1.5 * spread]
    report = {
        "input_rows": len(rows),
        "output_rows": len(cleaned),
        "duplicate_rows_removed": duplicates,
        "whitespace_cells_trimmed": whitespace_cells,
        "missing_values_by_column": {name: missing[name] for name in headers},
        "columns": headers,
        "validation_errors_by_column": errors,
        "possible_outliers_by_column": outliers,
        "transformations": [f"trimmed whitespace from {whitespace_cells} cell(s)", f"removed {duplicates} exact duplicate row(s)"],
    }
    return cleaned, report


def _temporary_path(destination: Path) -> Path:
    destination.parent.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile(prefix=f".{destination.name}.", suffix=".tmp", dir=destination.parent, delete=False) as stream:
        return Path(stream.name)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("input", type=Path, help="source CSV; never modified")
    parser.add_argument("--output", type=Path, help="cleaned CSV destination")
    parser.add_argument("--report", type=Path, help="JSON quality report destination")
    parser.add_argument("--schema", type=Path, help="optional JSON schema; see README")
    parser.add_argument("--yes", action="store_true", help="confirm writing the named output/report files")
    args = parser.parse_args(argv)
    if not args.input.is_file():
        parser.error(f"input is not a regular file: {args.input}")
    try:
        headers, rows, encoding = read_csv(args.input)
        schema = json.loads(args.schema.read_text(encoding="utf-8")) if args.schema else None
        cleaned, report = analyze(headers, rows, schema)
        report["encoding_used"] = encoding
        destinations = [path.resolve() for path in (args.output, args.report) if path]
        if args.input.resolve() in destinations:
            raise ValueError("output and report paths must differ from source; originals are preserved")
        if len(set(destinations)) != len(destinations):
            raise ValueError("CSV and report destinations must be different files")
        print(json.dumps(report, indent=2, ensure_ascii=False))
        if destinations and not args.yes:
            print("Preview complete; no files have been written yet.")
            try:
                answer = input("Preview complete. Write the named output file(s)? [y/N] ").strip().lower()
            except EOFError:
                answer = ""
            if answer not in ("y", "yes"):
                print("No files written.")
                return 0
        pending: list[tuple[Path, Path]] = []
        try:
            if args.output:
                temporary = _temporary_path(args.output)
                pending.append((temporary, args.output))
                with temporary.open("w", encoding="utf-8", newline="") as stream:
                    writer = csv.DictWriter(stream, fieldnames=headers, extrasaction="raise")
                    writer.writeheader()
                    writer.writerows(cleaned)
            if args.report:
                temporary = _temporary_path(args.report)
                pending.append((temporary, args.report))
                temporary.write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
            for temporary, destination in pending:
                os.replace(temporary, destination)
        finally:
            for temporary, _ in pending:
                temporary.unlink(missing_ok=True)
        return 0
    except (OSError, ValueError, csv.Error, json.JSONDecodeError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
