import base64
import json
import os
import tempfile
import unittest
from pathlib import Path

import main


class AcceptancePhase7Tests(unittest.TestCase):
    def setUp(self):
        self._old = os.environ.get("RAKSHA_SECRET")
        os.environ["RAKSHA_SECRET"] = "phase7-secret"

    def tearDown(self):
        if self._old is None:
            os.environ.pop("RAKSHA_SECRET", None)
        else:
            os.environ["RAKSHA_SECRET"] = self._old

    def test_hinglish_note_masked_aadhaar_and_insurance_id(self):
        note = (
            "Mareez Ka Naam: Kavita Verma\n"
            "Pita Ka Naam: Suresh Verma\n"
            "Pata: 14 Station Road, Gram Rampur\n"
            "Masked Aadhaar: XXXX-XXXX-4321\n"
            "Insurance ID: PMJAY-998811\n"
            "Diagnosis: Dengue NS1 positive, Paracetamol 500 mg SOS\n"
        )
        out = main.process_text(note, "opd/hinglish_note.txt", [])
        self.assertNotIn("Kavita Verma", out)
        self.assertNotIn("Suresh Verma", out)
        self.assertNotIn("14 Station Road", out)
        self.assertNotIn("XXXX-XXXX-4321", out)
        self.assertNotIn("PMJAY-998811", out)
        self.assertIn("Dengue NS1 positive", out)
        self.assertIn("Paracetamol 500 mg SOS", out)

    def test_parent_owned_json_result_and_multi_patient_abstention(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            inp, out = tmp_path / "in", tmp_path / "out"
            inp.mkdir()
            (inp / "sanjeevani_reg.csv").write_text(
                "uhid,patient_name,dob,sex\nSNJ-101,Asha Devi,1985-04-12,F\n",
                encoding="utf-8",
            )
            # Parent-owned JSON lab report: single top-level patient owns results
            (inp / "sanjeevani_lab.json").write_text(
                json.dumps({
                    "_export_meta": {"hospital": "Sanjeevani"},
                    "patient": {"name": "Asha Devi", "hospital_uhid": "SNJ-101"},
                    "results": [{"test": "Hb", "value": 13.1, "unit": "g/dL"}],
                }),
                encoding="utf-8",
            )
            # Ambiguous multi-patient JSON: no single patient owns all records
            (inp / "multi_patients.json").write_text(
                json.dumps({
                    "patients": [
                        {"patient_name": "Asha Devi", "uhid": "LOCAL-1"},
                        {"patient_name": "Rohan Das", "uhid": "LOCAL-2"},
                    ]
                }),
                encoding="utf-8",
            )
            main.run_pipeline(inp, out)
            recs = [json.loads(l) for l in (out / "records.jsonl").read_text(encoding="utf-8").splitlines()]
            by_file_loc = {(r["file"], r["loc"]): r["patient"] for r in recs}

            # Ambiguous multi-patient stays None
            self.assertIsNone(by_file_loc[("sanitized/multi_patients.json", "/patients/0")])
            self.assertIsNone(by_file_loc[("sanitized/multi_patients.json", "/patients/1")])

            # Parent-owned lab report: check whether /results/0 has a compatible injection point or abstains
            lab_json = json.loads((out / "sanitized/sanjeevani_lab.json").read_text(encoding="utf-8"))
            self.assertEqual(lab_json["results"][0]["value"], 13.1)
            # If records.jsonl claims a PSN for /results/0, it must appear inside results[0] (consistency rule)
            lab_psn = by_file_loc[("sanitized/sanjeevani_lab.json", "/results/0")]
            if lab_psn is not None:
                self.assertIn(lab_psn, json.dumps(lab_json["results"][0]))

    def test_non_content_channel_and_uncommon_encoding_and_malformed(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            inp, out = tmp_path / "in", tmp_path / "out"
            inp.mkdir()
            # UTF-16 LE with BOM
            (inp / "utf16_note.txt").write_bytes(
                "\ufeffPatient Name: Meera Joshi\nDiagnosis: Hypothyroidism\n".encode("utf-16")
            )
            # Corrupt bytes -> quarantined safely
            (inp / "corrupt.txt").write_bytes(b"\xff\xfe\x00\xd8bad")
            # Base64 attachment with Hinglish/masked Aadhaar
            b64 = base64.b64encode(b"Mareez Ka Naam: Meera Joshi\nMasked Aadhaar: XXXX-XXXX-9012\n").decode("ascii")
            (inp / "consent.json").write_text(
                json.dumps({"attachment": {"contentType": "text/plain", "data": b64}}),
                encoding="utf-8",
            )

            main.run_pipeline(inp, out)
            rep = json.loads((out / "report.json").read_text(encoding="utf-8"))
            statuses = sorted(e["status"] for e in rep["files"])
            self.assertEqual(statuses, ["quarantined", "sanitized", "sanitized"])

            utf16_out = (out / "sanitized/utf16_note.txt").read_text(encoding="utf-8")
            self.assertNotIn("Meera Joshi", utf16_out)
            self.assertIn("Hypothyroidism", utf16_out)

            consent_out = json.loads((out / "sanitized/consent.json").read_text(encoding="utf-8"))
            decoded = base64.b64decode(consent_out["attachment"]["data"]).decode("utf-8")
            self.assertNotIn("Meera Joshi", decoded)
            self.assertNotIn("XXXX-XXXX-9012", decoded)

    def test_fresh_variation_and_bounded_stress_500_records(self):
        # Fresh variation: TSV with Policy Number, masked Aadhaar in remarks, and Hinglish Pati Ka Naam
        tsv = (
            "uhid\tpatient_name\tpolicy_no\tremarks\n"
            "SNJ-8801\tNeha Gupta\tPOL-77881\tPati Ka Naam: Amit Gupta, ****-****-5566\n"
        )
        out_tsv = main.process_csv(tsv, "\t", "sanjeevani_extra.tsv", [])
        self.assertNotIn("Neha Gupta", out_tsv)
        self.assertNotIn("POL-77881", out_tsv)
        self.assertNotIn("Amit Gupta", out_tsv)
        self.assertNotIn("****-****-5566", out_tsv)

        # Bounded stress: 500-row CSV through run_pipeline
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            inp, out = tmp_path / "in", tmp_path / "out"
            inp.mkdir()
            rows = ["uhid,patient_name,phone,admission_date,discharge_date,district"]
            for i in range(500):
                rows.append(f"SNJ-{i:04d},Patient {i},98{i:08d},2026-01-01,2026-01-05,Lucknow")
            (inp / "sanjeevani_bulk.csv").write_text("\n".join(rows) + "\n", encoding="utf-8")
            rc, _ = main.run_pipeline(inp, out)
            self.assertEqual(rc, 0)
            rep = json.loads((out / "report.json").read_text(encoding="utf-8"))
            self.assertEqual(rep["counts"]["records_processed"], 500)


if __name__ == "__main__":
    unittest.main()
