import importlib.util
import tempfile
import unittest
from contextlib import redirect_stdout, redirect_stderr
from io import StringIO
from pathlib import Path
from unittest.mock import patch

MODULE_PATH = Path(__file__).parents[1] / "tools/job_tracker/tracker.py"
spec = importlib.util.spec_from_file_location("tracker", MODULE_PATH)
tracker = importlib.util.module_from_spec(spec)
spec.loader.exec_module(tracker)


class JobTrackerTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.db = tracker.connect(self.root / "jobs.sqlite3")

    def tearDown(self):
        self.db.close()
        self.temp.cleanup()

    def test_add_defaults_to_discovered_and_export_round_trips(self):
        record_id = tracker.add(self.db, {"company": "Example", "role": "QA"})
        self.assertEqual(record_id, 1)
        self.assertEqual(self.db.execute("SELECT status FROM applications").fetchone()[0], "Discovered")
        export = self.root / "export.csv"
        tracker.export_csv(self.db, export)
        other = tracker.connect(self.root / "other.sqlite3")
        try:
            self.assertEqual(tracker.import_csv(other, export), 1)
            row = other.execute("SELECT company, role, status FROM applications").fetchone()
            self.assertEqual(tuple(row), ("Example", "QA", "Discovered"))
        finally:
            other.close()

    def test_required_fields_and_status_are_validated(self):
        with self.assertRaisesRegex(ValueError, "company and role"):
            tracker.add(self.db, {"company": "", "role": "QA"})
        with self.assertRaisesRegex(ValueError, "invalid status"):
            tracker.add(self.db, {"company": "X", "role": "QA", "status": "Applied by AI"})

    def test_update_fields_and_dates_are_validated(self):
        record_id = tracker.add(self.db, {"company": "Example", "role": "QA"})
        tracker.update_field(self.db, record_id, "follow_up_date", "2026-11-05")
        self.assertEqual(self.db.execute("SELECT follow_up_date FROM applications").fetchone()[0], "2026-11-05")
        with self.assertRaisesRegex(ValueError, "real date"):
            tracker.update_field(self.db, record_id, "follow_up_date", "20261105")
        with self.assertRaisesRegex(ValueError, "actually submitted"):
            tracker.update_field(self.db, record_id, "status", "Applied")
        with self.assertRaisesRegex(ValueError, "applied_date"):
            tracker.update_field(self.db, record_id, "status", "Applied", confirm_applied=True)
        tracker.update_field(self.db, record_id, "applied_date", "2026-10-29")
        tracker.update_field(self.db, record_id, "status", "Applied", confirm_applied=True)
        self.assertEqual(self.db.execute("SELECT status FROM applications").fetchone()[0], "Applied")

    def test_delete_requires_existing_record(self):
        record_id = tracker.add(self.db, {"company": "Example", "role": "QA"})
        tracker.delete_record(self.db, record_id)
        self.assertEqual(self.db.execute("SELECT COUNT(*) FROM applications").fetchone()[0], 0)
        with self.assertRaisesRegex(ValueError, "no application"):
            tracker.delete_record(self.db, record_id)

    def test_cli_delete_and_export_decline_do_not_modify_files_or_records(self):
        record_id = tracker.add(self.db, {"company": "Example", "role": "QA"})
        stdout = StringIO()
        with redirect_stdout(stdout), patch("builtins.input", return_value="n"):
            self.assertEqual(tracker.main(["--db", str(self.root / "jobs.sqlite3"), "delete", str(record_id)]), 0)
        self.assertEqual(self.db.execute("SELECT COUNT(*) FROM applications").fetchone()[0], 1)
        destination = self.root / "existing.csv"
        destination.write_text("keep this\n")
        with redirect_stdout(stdout), patch("builtins.input", return_value="n"):
            self.assertEqual(tracker.main(["--db", str(self.root / "jobs.sqlite3"), "export", str(destination)]), 0)
        self.assertEqual(destination.read_text(), "keep this\n")

    def test_export_refuses_database_path(self):
        db_path = self.root / "jobs.sqlite3"
        tracker.add(self.db, {"company": "Example", "role": "QA"})
        err = StringIO()
        with redirect_stderr(err):
            self.assertEqual(tracker.main(["--db", str(db_path), "export", str(db_path), "--yes"]), 2)
        self.assertIn("differ from the SQLite database", err.getvalue())
        self.assertEqual(self.db.execute("SELECT COUNT(*) FROM applications").fetchone()[0], 1)

    def test_user_text_is_parameterized_and_searchable(self):
        name = "X' OR 1=1 --"
        tracker.add(self.db, {"company": name, "role": "QA"})
        out = StringIO()
        with redirect_stdout(out):
            self.assertEqual(tracker.main(["--db", str(self.root / "jobs.sqlite3"), "list", "--search", name]), 0)
        self.assertIn(name, out.getvalue())
        self.assertIn("1 record(s)", out.getvalue())

    def test_import_requires_header_and_row_errors_are_reported(self):
        source = self.root / "bad.csv"
        source.write_text("company,role,status\nGood,QA,Discovered\nX,QA,Fake status\n", encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "row 3"):
            tracker.import_csv(self.db, source)
        self.assertEqual(self.db.execute("SELECT COUNT(*) FROM applications").fetchone()[0], 0)
        source.write_text("title,company\nQA,X\n", encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "header must include"):
            tracker.import_csv(self.db, source)

    def test_malformed_csv_is_reported_without_partial_import(self):
        source = self.root / "malformed.csv"
        source.write_text('company,role\n"unterminated,QA\n', encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "could not read CSV"):
            tracker.import_csv(self.db, source)
        self.assertEqual(self.db.execute("SELECT COUNT(*) FROM applications").fetchone()[0], 0)

    def test_import_rejects_unconfirmed_applied_state_atomically(self):
        source = self.root / "applied.csv"
        source.write_text("company,role,status,applied_date\nExample,QA,Applied,2026-10-29\n", encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "actually submitted"):
            tracker.import_csv(self.db, source)
        self.assertEqual(tracker.import_csv(self.db, source, confirm_applied=True), 1)


if __name__ == "__main__":
    unittest.main()
