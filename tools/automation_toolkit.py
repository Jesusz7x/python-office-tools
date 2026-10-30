#!/usr/bin/env python3
"""Preview-first local file operations for small office workflows."""
from __future__ import annotations

import argparse
import csv
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import re
import sys
from tempfile import NamedTemporaryFile
from typing import Any


def files_in(folder: Path, *, recursive: bool = False) -> list[Path]:
    if not folder.is_dir():
        raise ValueError(f"not a directory: {folder}")
    entries = folder.rglob("*") if recursive else folder.iterdir()
    return sorted((path for path in entries if path.is_file() and not path.is_symlink()), key=lambda path: str(path).casefold())


def plan_organize(folder: Path, mode: str) -> list[tuple[Path, Path]]:
    root = folder.resolve()
    reservations: set[Path] = set()
    plan = []
    for source in files_in(root):
        if mode == "extension":
            group = source.suffix.lower().lstrip(".") or "no_extension"
            relative = Path(group) / source.name
        else:
            stamp = datetime.fromtimestamp(source.stat().st_mtime, timezone.utc)
            relative = Path(f"{stamp.year:04d}") / f"{stamp.month:02d}" / source.name
        destination = _unique_path(root / relative, reservations, source)
        if destination != source:
            reservations.add(destination)
            plan.append((source, destination))
    return plan


def _unique_path(candidate: Path, reservations: set[Path], source: Path) -> Path:
    if candidate == source:
        return candidate
    if not candidate.exists() and candidate not in reservations:
        return candidate
    number = 2
    while True:
        alternative = candidate.with_name(f"{candidate.stem}_{number}{candidate.suffix}")
        if not alternative.exists() and alternative not in reservations:
            return alternative
        number += 1


def plan_rename(folder: Path, pattern: str, replacement: str) -> list[tuple[Path, Path]]:
    try:
        compiled = re.compile(pattern)
    except re.error as exc:
        raise ValueError(f"invalid rename pattern: {exc}") from exc
    root = folder.resolve()
    reservations: set[Path] = set()
    plan = []
    for source in files_in(root):
        name = compiled.sub(replacement, source.name)
        if name in ("", ".", "..") or Path(name).name != name:
            raise ValueError(f"replacement produces an unsafe file name for {source.name!r}")
        destination = _unique_path(root / name, reservations, source)
        if destination != source:
            reservations.add(destination)
            plan.append((source, destination))
    return plan


def apply_moves(plan: list[tuple[Path, Path]]) -> list[str]:
    destinations = [destination for _, destination in plan]
    if len(set(destinations)) != len(destinations):
        raise ValueError("planned destinations collide; no files moved")
    for source, destination in plan:
        if not source.exists():
            raise FileNotFoundError(f"source disappeared: {source}")
        if destination.exists():
            raise FileExistsError(f"destination exists; refusing to overwrite: {destination}")
    completed = []
    for source, destination in plan:
        destination.parent.mkdir(parents=True, exist_ok=True)
        source.rename(destination)
        completed.append(f"{source} -> {destination}")
    return completed


def duplicate_groups(folder: Path) -> list[dict[str, Any]]:
    by_hash: dict[str, list[Path]] = {}
    for path in files_in(folder, recursive=True):
        digest = hashlib.sha256()
        with path.open("rb") as stream:
            for chunk in iter(lambda: stream.read(1024 * 1024), b""):
                digest.update(chunk)
        by_hash.setdefault(digest.hexdigest(), []).append(path)
    return [{"sha256": digest, "files": [str(path) for path in paths]} for digest, paths in sorted(by_hash.items()) if len(paths) > 1]


def folder_report(folder: Path) -> list[dict[str, Any]]:
    root = folder.resolve()
    records = []
    for path in files_in(root, recursive=True):
        stat = path.stat()
        records.append({"relative_path": str(path.relative_to(root)), "name": path.name, "extension": path.suffix.lower(), "bytes": stat.st_size, "modified_utc": datetime.fromtimestamp(stat.st_mtime, timezone.utc).isoformat()})
    return records


def validate_structure(folder: Path, required: list[str]) -> list[str]:
    root = folder.resolve()
    missing = []
    for item in required:
        relative = Path(item)
        if relative.is_absolute() or ".." in relative.parts:
            raise ValueError(f"required paths must stay inside the selected root: {item}")
        if not (root / relative).is_dir():
            missing.append(item)
    return missing


def convert_file(source: Path, destination: Path, output_format: str) -> int:
    if source.resolve() == destination.resolve():
        raise ValueError("conversion output must differ from source")
    if output_format not in ("csv", "json"):
        raise ValueError("output format must be csv or json")
    if output_format == "json":
        with source.open("r", encoding="utf-8-sig", newline="") as stream:
            reader = csv.DictReader(stream, strict=True)
            if not reader.fieldnames or len(set(reader.fieldnames)) != len(reader.fieldnames):
                raise ValueError("CSV must have unique, non-empty headers")
            rows = list(reader)
            if any(None in row for row in rows):
                raise ValueError("CSV row contains more values than the header")
        payload = json.dumps(rows, indent=2, ensure_ascii=False) + "\n"
    else:
        try:
            rows = json.loads(source.read_text(encoding="utf-8"))
        except json.JSONDecodeError as exc:
            raise ValueError(f"invalid JSON input: {exc}") from exc
        if not isinstance(rows, list) or any(not isinstance(row, dict) for row in rows):
            raise ValueError("JSON input must be an array of objects")
        if any(not isinstance(value, (str, int, float, bool, type(None))) for row in rows for value in row.values()):
            raise ValueError("nested JSON values cannot be represented safely in CSV")
        fields = list(dict.fromkeys(key for row in rows for key in row))
        if not fields and rows:
            raise ValueError("JSON objects contain no fields")
        from io import StringIO
        buffer = StringIO(newline="")
        writer = csv.DictWriter(buffer, fieldnames=fields, extrasaction="raise")
        writer.writeheader()
        writer.writerows(rows)
        payload = buffer.getvalue()
    destination.parent.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile(prefix=f".{destination.name}.", suffix=".tmp", dir=destination.parent, delete=False, mode="w", encoding="utf-8", newline="") as stream:
        temporary = Path(stream.name)
        stream.write(payload)
    try:
        os.replace(temporary, destination)
    finally:
        temporary.unlink(missing_ok=True)
    return len(rows)


def confirm(action: str, *, yes: bool) -> bool:
    if yes:
        return True
    try:
        return input(f"{action} [y/N] ").strip().lower() in ("y", "yes")
    except EOFError:
        return False


def write_error_log(path: Path, command: str, message: str) -> None:
    record = {"timestamp_utc": datetime.now(timezone.utc).isoformat(), "command": command, "error": message}
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as stream:
        stream.write(json.dumps(record, ensure_ascii=False) + "\n")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--log", type=Path, help="optional JSONL error log path")
    sub = parser.add_subparsers(dest="command", required=True)
    organize = sub.add_parser("organize", help="preview or move top-level files into extension/date folders")
    organize.add_argument("folder", type=Path)
    organize.add_argument("--mode", choices=("extension", "date"), default="extension")
    organize.add_argument("--apply", action="store_true")
    organize.add_argument("--yes", action="store_true")
    rename = sub.add_parser("rename", help="preview or regex-rename top-level files")
    rename.add_argument("folder", type=Path)
    rename.add_argument("--pattern", required=True)
    rename.add_argument("--replace", required=True)
    rename.add_argument("--apply", action="store_true")
    rename.add_argument("--yes", action="store_true")
    sub.add_parser("duplicates", help="hash files recursively; report duplicate groups only").add_argument("folder", type=Path)
    report = sub.add_parser("report", help="write a recursive folder inventory CSV")
    report.add_argument("folder", type=Path)
    report.add_argument("--output", type=Path, required=True)
    report.add_argument("--yes", action="store_true")
    validate = sub.add_parser("validate", help="check required subdirectories")
    validate.add_argument("folder", type=Path)
    validate.add_argument("--required", nargs="+", required=True)
    convert = sub.add_parser("convert", help="convert simple CSV and JSON arrays without losing source")
    convert.add_argument("source", type=Path)
    convert.add_argument("--format", choices=("csv", "json"), required=True)
    convert.add_argument("--output", type=Path, required=True)
    convert.add_argument("--apply", action="store_true")
    convert.add_argument("--yes", action="store_true")
    args = parser.parse_args(argv)
    try:
        if args.command in ("organize", "rename"):
            plan = plan_organize(args.folder, args.mode) if args.command == "organize" else plan_rename(args.folder, args.pattern, args.replace)
            for source, destination in plan:
                print(f"{source} -> {destination}")
            print(f"Preview: {len(plan)} move(s); source files are not changed.")
            if args.apply:
                if confirm("Apply this complete plan?", yes=args.yes):
                    print(f"Completed {len(apply_moves(plan))} move(s).")
                else:
                    print("No files moved.")
        elif args.command == "duplicates":
            groups = duplicate_groups(args.folder)
            print(json.dumps(groups, indent=2, ensure_ascii=False))
            print(f"{len(groups)} duplicate group(s); no files deleted.")
        elif args.command == "validate":
            missing = validate_structure(args.folder, args.required)
            print(json.dumps({"root": str(args.folder.resolve()), "required_directories": args.required, "missing": missing}, indent=2))
            if missing:
                if args.log:
                    write_error_log(args.log, args.command, f"missing required directories: {', '.join(missing)}")
                return 1
        elif args.command == "report":
            if args.output.resolve() == args.folder.resolve():
                raise ValueError("report output cannot be the input directory")
            if args.output.exists() and not confirm(f"Replace existing file {args.output}?", yes=args.yes):
                print("No report written.")
                return 0
            records = folder_report(args.folder)
            args.output.parent.mkdir(parents=True, exist_ok=True)
            fields = ("relative_path", "name", "extension", "bytes", "modified_utc")
            with NamedTemporaryFile(prefix=f".{args.output.name}.", suffix=".tmp", dir=args.output.parent, delete=False, mode="w", encoding="utf-8", newline="") as stream:
                temporary = Path(stream.name)
                writer = csv.DictWriter(stream, fieldnames=fields)
                writer.writeheader()
                writer.writerows(records)
            try:
                os.replace(temporary, args.output)
            finally:
                temporary.unlink(missing_ok=True)
            print(json.dumps({"files_reported": len(records), "output": str(args.output)}, indent=2))
        elif args.command == "convert":
            if args.output.resolve() == args.source.resolve():
                raise ValueError("conversion output must differ from source")
            if not args.apply:
                print(f"Preview: convert {args.source} to {args.format} at {args.output}; no file written. Use --apply to continue.")
            elif not confirm("Write the converted output?", yes=args.yes):
                print("No file written.")
            else:
                count = convert_file(args.source, args.output, args.format)
                print(f"Converted {count} record(s) to {args.output}; source preserved.")
    except (OSError, csv.Error, json.JSONDecodeError, ValueError, re.error) as exc:
        print(f"error: {exc}", file=sys.stderr)
        if args.log:
            try:
                write_error_log(args.log, args.command, str(exc))
            except OSError as log_error:
                print(f"error: could not write log: {log_error}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
