import csv
import io
import json
import os
import tempfile
import unittest
from pathlib import Path

import main


class PseudonymExport5ATests(unittest.TestCase):
    def setUp(self):
        main.Stats.identifiers = 0
        main.Stats.records = 0
        main.Stats.linked = 0
        self._old_secret = os.environ.get("RAKSHA_SECRET")
        os.environ["RAKSHA_SECRET"] = "test-secret-5a"

    def tearDown(self):
        if self._old_secret is None:
            os.environ.pop("RAKSHA_SECRET", None)
        else:
            os.environ["RAKSHA_SECRET"] = self._old_secret

    def test_cross_format_psn_injection_renamed_path_abstention_and_conflict(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            inp = tmp_path / "in"
            out = tmp_path / "out"
            inp.mkdir()

            # Linked group 1: CSV + renamed TXT + JSON list with PII key
            (inp / "sanjeevani_reg.csv").write_text(
                "uhid,patient_name,dob,sex\nSNJ-101,Asha Devi,1985-04-12,F\n",
                encoding="utf-8",
            )
            (inp / "Discharge_Summary_Asha_Devi_SNJ-101.txt").write_text(
                "मरीज़ का नाम: आशा देवी\nयूएचआईडी: SNJ-101\nDiagnosis: Viral fever\n",
                encoding="utf-8",
            )
            (inp / "sanjeevani_opd.json").write_text(
                json.dumps({
                    "_export_meta": {"hospital": "Sanjeevani"},
                    "visits_9876543210": [{"uhid": "SNJ-101", "patient_name": "Asha Devi", "bp": "120/80"}],
                }),
                encoding="utf-8",
            )
            # Conflicting identity (same name, different DOB/UHID) -> must NOT merge with group 1
            (inp / "sanjeevani_other.csv").write_text(
                "uhid,patient_name,dob,sex\nSNJ-202,Asha Devi,1992-08-20,F\n",
                encoding="utf-8",
            )
            # Abstention (bare name only) -> patient: null
            (inp / "ambiguous.txt").write_text(
                "Patient Name: Asha Devi\nDiagnosis: Cough\n",
                encoding="utf-8",
            )

            rc, _ = main.run_pipeline(inp, out)
            self.assertEqual(rc, 0)

            recs = [json.loads(line) for line in (out / "records.jsonl").read_text(encoding="utf-8").splitlines()]
            by_file = {r["file"]: r for r in recs}

            # CSV, renamed TXT, and JSON all share the exact same PSN
            csv_rec = by_file["sanitized/sanjeevani_reg.csv"]
            json_rec = by_file["sanitized/sanjeevani_opd.json"]
            txt_rec = next(r for f, r in by_file.items() if f.startswith("sanitized/doc_") and f.endswith(".txt"))

            psn = csv_rec["patient"]
            self.assertIsNotNone(psn)
            self.assertTrue(psn.startswith("PSN-"))
            self.assertEqual(json_rec["patient"], psn)
            self.assertEqual(txt_rec["patient"], psn)
            # JSON list key had PII so its output locator safely fell back to "doc"
            self.assertEqual(json_rec["loc"], "doc")

            # Verify PSN actually appears inside each exported record
            csv_rows = list(csv.reader(io.StringIO((out / csv_rec["file"]).read_text(encoding="utf-8"))))
            self.assertEqual(csv_rows[1][0], psn)
            self.assertEqual(csv_rows[1][1], "[PATIENT_NAME]")

            txt_content = (out / txt_rec["file"]).read_text(encoding="utf-8")
            self.assertIn(psn, txt_content)
            self.assertNotIn("SNJ-101", txt_content)

            json_content = json.loads((out / json_rec["file"]).read_text(encoding="utf-8"))
            self.assertEqual(json_content["visits_[NAME]" if "visits_[NAME]" in json_content else next(k for k in json_content if k != "_export_meta")][0]["uhid"], psn)

            # Conflicting identity and abstention stay null and unmerged
            self.assertIsNone(by_file["sanitized/sanjeevani_other.csv"]["patient"])
            self.assertIsNone(by_file["sanitized/ambiguous.txt"]["patient"])

    def test_distinct_groups_never_share_psn(self):
        groups = {("a.csv", "row:0"): "GRP-0001", ("b.csv", "row:0"): "GRP-0002"}
        psns = main.assign_group_pseudonyms(groups, secret=b"s1")
        self.assertEqual(len(set(psns.values())), 2)


if __name__ == "__main__":
    unittest.main()
