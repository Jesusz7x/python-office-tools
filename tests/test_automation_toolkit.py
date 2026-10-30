import importlib.util
import csv
import json
import tempfile
import unittest
from contextlib import redirect_stdout, redirect_stderr
from io import StringIO
from pathlib import Path
from unittest.mock import patch

MODULE_PATH = Path(__file__).parents[1] / "tools/automation_toolkit.py"
spec = importlib.util.spec_from_file_location("automation_toolkit", MODULE_PATH)
automation = importlib.util.module_from_spec(spec)
spec.loader.exec_module(automation)


class AutomationToolkitTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)

    def tearDown(self):
        self.temp.cleanup()

    def test_organize_preview_and_apply_never_overwrite(self):
        source = self.root / "notes.txt"
        source.write_text("keep")
        plan = automation.plan_organize(self.root, "extension")
        self.assertEqual(len(plan), 1)
        self.assertTrue(source.exists())
        automation.apply_moves(plan)
        self.assertFalse(source.exists())
        self.assertEqual((self.root / "txt/notes.txt").read_text(), "keep")

    def test_rename_preview_and_unsafe_replacement(self):
        source = self.root / "draft_old.txt"
        source.write_text("x")
        plan = automation.plan_rename(self.root, "_old", "")
        self.assertTrue(source.exists())
        self.assertEqual(plan[0][1].name, "draft.txt")
        with self.assertRaisesRegex(ValueError, "unsafe file name"):
            automation.plan_rename(self.root, "draft_old", "../outside")

    def test_hash_duplicates_only_report_and_folder_report(self):
        (self.root / "a.txt").write_text("same")
        (self.root / "b.txt").write_text("same")
        groups = automation.duplicate_groups(self.root)
        self.assertEqual(len(groups), 1)
        self.assertEqual(len(groups[0]["files"]), 2)
        self.assertTrue((self.root / "a.txt").exists())
        self.assertEqual(len(automation.folder_report(self.root)), 2)

    def test_validate_folder_structure_and_reject_traversal(self):
        (self.root / "incoming").mkdir()
        self.assertEqual(automation.validate_structure(self.root, ["incoming", "processed"]), ["processed"])
        with self.assertRaisesRegex(ValueError, "stay inside"):
            automation.validate_structure(self.root, ["../outside"])

    def test_csv_json_conversion_preserves_source_and_data(self):
        source = self.root / "source.csv"
        output = self.root / "result.json"
        source.write_text('id,name\n1,"A, B"\n', encoding="utf-8")
        self.assertEqual(automation.convert_file(source, output, "json"), 1)
        self.assertEqual(json.loads(output.read_text()), [{"id": "1", "name": "A, B"}])
        self.assertTrue(source.exists())
        back = self.root / "back.csv"
        automation.convert_file(output, back, "csv")
        self.assertIn('"A, B"', back.read_text())

    def test_conversion_rejects_nested_json_and_same_path(self):
        source = self.root / "source.json"
        source.write_text('[{"nested":{"x":1}}]', encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "nested JSON"):
            automation.convert_file(source, self.root / "out.csv", "csv")
        with self.assertRaisesRegex(ValueError, "differ from source"):
            automation.convert_file(source, source, "json")

    def test_cli_declined_move_and_optional_error_log(self):
        source = self.root / "notes.txt"
        source.write_text("keep")
        with redirect_stdout(StringIO()), patch("builtins.input", return_value="n"):
            self.assertEqual(automation.main(["organize", str(self.root), "--apply"]), 0)
        self.assertTrue(source.exists())
        log = self.root / "errors.jsonl"
        with redirect_stdout(StringIO()), redirect_stderr(StringIO()):
            self.assertEqual(automation.main(["--log", str(log), "validate", str(self.root), "--required", "missing"]), 1)
        record = json.loads(log.read_text().splitlines()[0])
        self.assertEqual(record["command"], "validate")

    def test_cli_confirmed_organize_rename_report_and_conversion(self):
        with redirect_stdout(StringIO()):
            org=self.root/"org";org.mkdir();(org/"a.txt").write_text("a")
            self.assertEqual(automation.main(["organize",str(org),"--mode","extension","--apply","--yes"]),0)
            self.assertTrue((org/"txt/a.txt").exists())
            rename=self.root/"rename";rename.mkdir();(rename/"old_name.txt").write_text("x")
            self.assertEqual(automation.main(["rename",str(rename),"--pattern","old_","--replace","","--apply","--yes"]),0)
            self.assertTrue((rename/"name.txt").exists())
            report=self.root/"files.csv"
            self.assertEqual(automation.main(["report",str(rename),"--output",str(report)]),0)
            with report.open(newline="",encoding="utf-8") as stream:
                self.assertEqual(len(list(csv.DictReader(stream))),1)
            source=self.root/"rows.csv";source.write_text("id\n1\n",encoding="utf-8")
            target=self.root/"rows.json"
            self.assertEqual(automation.main(["convert",str(source),"--format","json","--output",str(target),"--apply","--yes"]),0)
            self.assertEqual(json.loads(target.read_text()),[{"id":"1"}])


if __name__ == "__main__":
    unittest.main()
