import importlib.util
import csv
import json
from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
import tempfile
import unittest
from pathlib import Path

MODULE_PATH=Path(__file__).parents[1]/"tools/csv_reconcile.py"
spec=importlib.util.spec_from_file_location("csv_reconcile",MODULE_PATH)
reconcile=importlib.util.module_from_spec(spec);spec.loader.exec_module(reconcile)

class CsvReconcileTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.root=Path(self.temp.name)
        self.left=self.root/"left.csv";self.right=self.root/"right.csv"
        self.left.write_text("id,name,amount\n1,Ana,10\n2,Luis,20\n",encoding="utf-8")
        self.right.write_text("id,name,amount\n1,Ana,12\n3,Sam,30\n",encoding="utf-8")
    def tearDown(self): self.temp.cleanup()
    def test_reconcile_reports_matches_differences_and_unmatched(self):
        result=reconcile.reconcile(self.left,self.right,"id")
        self.assertEqual(result["summary"]["matched_keys"],1)
        self.assertEqual(result["summary"]["matched_rows_with_changes"],1)
        self.assertEqual(result["matched"][0]["changed_fields"],"amount")
        self.assertEqual(result["left_only"][0]["id"],"2")
        self.assertEqual(result["right_only"][0]["id"],"3")
    def test_rejects_missing_empty_duplicate_keys(self):
        with self.assertRaisesRegex(ValueError,"must exist in both"):
            reconcile.reconcile(self.left,self.right,"unknown")
        self.left.write_text("id,name\n,No key\n",encoding="utf-8")
        with self.assertRaisesRegex(ValueError,"empty key"):
            reconcile.reconcile(self.left,self.right,"id")
        self.left.write_text("id,name\n1,A\n1,B\n",encoding="utf-8")
        with self.assertRaisesRegex(ValueError,"duplicate key"):
            reconcile.reconcile(self.left,self.right,"id")
    def test_outputs_are_valid_and_inputs_are_preserved(self):
        original=self.left.read_bytes();out=self.root/"results"
        self.assertEqual(reconcile.main([str(self.left),str(self.right),"--key","id","--output-dir",str(out),"--yes"]),0)
        with (out/"matched.csv").open(newline="",encoding="utf-8") as stream:
            rows=list(csv.DictReader(stream))
        self.assertEqual(rows[0]["left__amount"],"10")
        self.assertEqual(json.loads((out/"summary.json").read_text())["right_only_keys"],1)
        self.assertEqual(self.left.read_bytes(),original)
    def test_output_names_cannot_overwrite_inputs(self):
        collision_dir=self.root/"collision";collision_dir.mkdir()
        left=collision_dir/"matched.csv";left.write_text("id\n1\n",encoding="utf-8")
        right=collision_dir/"right.csv";right.write_text("id\n1\n",encoding="utf-8")
        before=left.read_bytes()
        with redirect_stderr(StringIO()), redirect_stdout(StringIO()):
            result=reconcile.main([str(left),str(right),"--key","id","--output-dir",str(collision_dir),"--yes"])
        self.assertEqual(result,2)
        self.assertEqual(left.read_bytes(),before)

if __name__=="__main__":unittest.main()
