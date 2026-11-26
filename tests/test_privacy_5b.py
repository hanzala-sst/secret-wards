import csv
import datetime as dt
import io
import json
import os
import tempfile
import unittest
from pathlib import Path

import main


class Privacy5BTests(unittest.TestCase):
    def setUp(self):
        main.Stats.identifiers = 0
        main.Stats.records = 0
        main.Stats.linked = 0
        main.Stats.generalized = 0
        main.Stats.suppressed = 0
        self._old_secret = os.environ.get("RAKSHA_SECRET")

    def tearDown(self):
        if self._old_secret is None:
            os.environ.pop("RAKSHA_SECRET", None)
        else:
            os.environ["RAKSHA_SECRET"] = self._old_secret

    def test_same_secret_deterministic_and_different_secret_shifts_dates_preserving_stay(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            inp = tmp_path / "in"
            inp.mkdir()
            (inp / "sanjeevani_claims.csv").write_text(
                "uhid,patient_name,admission_date,discharge_date,district,age\n"
                "SNJ-701,Asha Devi,2026-03-01,2026-03-10,Lucknow,48\n",
                encoding="utf-8",
            )
            (inp / "sanjeevani_ds.txt").write_text(
                "Patient Name: Asha Devi\nUHID: SNJ-701\nDate of Admission: 2026-03-01\n"
                "Date of Discharge: 2026-03-10\nDOB: 1978-05-12\nAddress: 12 MG Road\n",
                encoding="utf-8",
            )

            out1 = tmp_path / "out1"
            out2 = tmp_path / "out2"
            out3 = tmp_path / "out3"

            os.environ["RAKSHA_SECRET"] = "secret-alpha"
            main.run_pipeline(inp, out1)
            main.run_pipeline(inp, out2)

            os.environ["RAKSHA_SECRET"] = "secret-beta"
            main.run_pipeline(inp, out3)

            # Same secret -> byte-identical sanitized/ and records.jsonl
            self.assertEqual(
                (out1 / "sanitized/sanjeevani_claims.csv").read_bytes(),
                (out2 / "sanitized/sanjeevani_claims.csv").read_bytes(),
            )
            self.assertEqual((out1 / "records.jsonl").read_bytes(), (out2 / "records.jsonl").read_bytes())

            # Different secret -> different PSN and different shifted dates, but same 9-day stay & grouping
            r1 = list(csv.reader(io.StringIO((out1 / "sanitized/sanjeevani_claims.csv").read_text(encoding="utf-8"))))
            r3 = list(csv.reader(io.StringIO((out3 / "sanitized/sanjeevani_claims.csv").read_text(encoding="utf-8"))))
            self.assertNotEqual(r1[1][0], r3[1][0])  # PSN changed
            self.assertNotEqual(r1[1][2], r3[1][2])  # admission_date shifted differently
            self.assertEqual(r1[1][4], "Lucknow")     # district preserved
            self.assertEqual(r1[1][5], "45-49")       # 5-year age band

            stay1 = (dt.date.fromisoformat(r1[1][3]) - dt.date.fromisoformat(r1[1][2])).days
            stay3 = (dt.date.fromisoformat(r3[1][3]) - dt.date.fromisoformat(r3[1][2])).days
            self.assertEqual(stay1, 9)
            self.assertEqual(stay3, 9)

            txt1 = (out1 / "sanitized/sanjeevani_ds.txt").read_text(encoding="utf-8")
            self.assertIn(r1[1][2], txt1)  # TXT and CSV share identical shifted admission_date
            self.assertIn("DOB: [DOB]", txt1)
            self.assertIn("Address: [ADDRESS]", txt1)
            self.assertNotIn("1978-05-12", txt1)

    def test_dob_age_sex_pin_and_report_counters(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            inp = tmp_path / "in"
            out = tmp_path / "out"
            inp.mkdir()
            (inp / "lab_results.csv").write_text(
                "patient_name,age_sex,pin,district,test,result\n"
                "Rohan Das,34/M,226001,Hardoi,Hb,14.1\n",
                encoding="utf-8",
            )
            os.environ["RAKSHA_SECRET"] = "secret-alpha"
            main.run_pipeline(inp, out)

            rows = list(csv.reader(io.StringIO((out / "sanitized/lab_results.csv").read_text(encoding="utf-8"))))
            self.assertEqual(rows[1], ["[PATIENT_NAME]", "30-34/M", "[PIN]", "Hardoi", "Hb", "14.1"])
            rep = json.loads((out / "report.json").read_text(encoding="utf-8"))
            self.assertEqual(rep["counts"]["records_generalized"], 1)
            self.assertEqual(rep["counts"]["records_suppressed"], 0)


if __name__ == "__main__":
    unittest.main()
