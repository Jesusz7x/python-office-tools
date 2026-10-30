import importlib.util
import csv
import json
import tempfile
import unittest
from contextlib import redirect_stdout, redirect_stderr
from io import StringIO
from pathlib import Path
from unittest.mock import patch

MODULE_PATH = Path(__file__).parents[1] / "projects/01-data-cleaner/clean_csv.py"
spec = importlib.util.spec_from_file_location("clean_csv", MODULE_PATH)
clean_csv = importlib.util.module_from_spec(spec)
spec.loader.exec_module(clean_csv)


class DataCleanerTests(unittest.TestCase):
    def test_trim_missing_and_remove_exact_duplicate(self):
        headers = ["name", "qty"]
        rows = [{"name": " Ana ", "qty": "2"}, {"name": "Ana", "qty": "2"}, {"name": "Luis", "qty": ""}]
        cleaned, report = clean_csv.analyze(headers, rows)
        self.assertEqual(cleaned, [{"name": "Ana", "qty": "2"}, {"name": "Luis", "qty": ""}])
        self.assertEqual(report["duplicate_rows_removed"], 1)
        self.assertEqual(report["missing_values_by_column"]["qty"], 1)

    def test_reads_utf8_bom(self):
        with tempfile.TemporaryDirectory() as folder:
            source = Path(folder) / "in.csv"
            source.write_text("\ufeffa,b\n1,2\n", encoding="utf-8")
            headers, rows, encoding = clean_csv.read_csv(source)
            self.assertEqual(headers, ["a", "b"])
            self.assertEqual(rows, [{"a": "1", "b": "2"}])
            self.assertEqual(encoding, "utf-8-sig")

    def test_reads_windows_1252(self):
        with tempfile.TemporaryDirectory() as folder:
            source = Path(folder) / "in.csv"
            source.write_bytes("name\nJosé\n".encode("cp1252"))
            headers, rows, encoding = clean_csv.read_csv(source)
            self.assertEqual(rows[0]["name"], "José")
            self.assertEqual(encoding, "cp1252")

    def test_rejects_extra_columns_and_duplicate_headers(self):
        with tempfile.TemporaryDirectory() as folder:
            source = Path(folder) / "in.csv"
            source.write_text("a,b\n1,2,3\n", encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "more fields"):
                clean_csv.read_csv(source)
            source.write_text("a, a \n1,2\n", encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "duplicate column"):
                clean_csv.read_csv(source)

    def test_cli_preserves_source_and_rejects_overwrite(self):
        with tempfile.TemporaryDirectory() as folder:
            source = Path(folder) / "input.csv"
            original = "x\n 1 \n"
            source.write_text(original)
            self.assertEqual(clean_csv.main([str(source), "--output", str(source)]), 2)
            self.assertEqual(source.read_text(), original)

    def test_schema_checks_email_integer_date_and_reports_outlier(self):
        headers = ["email", "qty", "date"]
        rows = [
            {"email": "a@example.com", "qty": "1", "date": "2025-01-01"},
            {"email": "b@example.com", "qty": "1", "date": "2025-01-02"},
            {"email": "bad", "qty": "3", "date": "bad-date"},
            {"email": "c@example.com", "qty": "1", "date": "2025-01-04"},
            {"email": "d@example.com", "qty": "2", "date": "2025-01-05"},
            {"email": "e@example.com", "qty": "2", "date": "2025-01-06"},
            {"email": "f@example.com", "qty": "2", "date": "2025-01-07"},
            {"email": "g@example.com", "qty": "100", "date": "2025-01-08"},
        ]
        _, report = clean_csv.analyze(headers, rows, {"columns": {
            "email": {"type": "email", "required": True},
            "qty": {"type": "integer", "required": True, "outliers": True},
            "date": {"type": "date"},
        }})
        self.assertEqual(len(report["validation_errors_by_column"]["email"]), 1)
        self.assertEqual(len(report["validation_errors_by_column"]["date"]), 1)
        self.assertEqual(report["possible_outliers_by_column"]["qty"][0]["value"], 100.0)

    def test_identifier_pattern_numeric_bounds_and_strict_iso_date(self):
        headers = ["id", "qty", "date"]
        rows = [{"id": "bad-1", "qty": "0", "date": "20261030"}]
        _, report = clean_csv.analyze(headers, rows, {"columns": {
            "id": {"type": "identifier", "pattern": "^ORD-[0-9]{3}$", "required": True},
            "qty": {"type": "integer", "min": 1, "max": 20},
            "date": {"type": "date"},
        }})
        self.assertEqual(len(report["validation_errors_by_column"]["id"]), 1)
        self.assertIn("minimum", report["validation_errors_by_column"]["qty"][0]["message"])
        self.assertIn("ISO 8601", report["validation_errors_by_column"]["date"][0]["message"])
        with self.assertRaisesRegex(ValueError, "requires an explicit pattern"):
            clean_csv.analyze(headers, [], {"columns": {"id": {"type": "identifier"}}})

    def test_declined_confirmation_writes_no_output(self):
        with tempfile.TemporaryDirectory() as folder:
            source = Path(folder) / "in.csv"
            target = Path(folder) / "out.csv"
            source.write_text("x\n1\n")
            target.write_text("existing data\n")
            output = StringIO()
            with redirect_stdout(output), redirect_stderr(StringIO()):
                with patch("builtins.input", return_value="n"):
                    result = clean_csv.main([str(source), "--output", str(target)])
            self.assertEqual(result, 0)
            self.assertEqual(target.read_text(), "existing data\n")
            self.assertIn("Preview complete", output.getvalue())

    def test_confirmed_outputs_are_valid_and_source_is_preserved(self):
        with tempfile.TemporaryDirectory() as folder:
            source = Path(folder) / "input.csv"
            output = Path(folder) / "clean.csv"
            report = Path(folder) / "report.json"
            original = "name,qty\n A ,2\nA,2\nB,\n"
            source.write_text(original, encoding="utf-8")
            with redirect_stdout(StringIO()):
                result = clean_csv.main([str(source), "--output", str(output), "--report", str(report), "--yes"])
            self.assertEqual(result, 0)
            self.assertEqual(source.read_text(encoding="utf-8"), original)
            with output.open(newline="", encoding="utf-8") as stream:
                rows = list(csv.DictReader(stream))
            self.assertEqual(rows, [{"name": "A", "qty": "2"}, {"name": "B", "qty": ""}])
            self.assertEqual(json.loads(report.read_text(encoding="utf-8"))["duplicate_rows_removed"], 1)


if __name__ == "__main__":
    unittest.main()
