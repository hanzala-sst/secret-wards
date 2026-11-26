import base64
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

import main


class Channel3BTests(unittest.TestCase):
    def setUp(self):
        main.Stats.identifiers = 0
        main.Stats.records = 0
        main.Stats.linked = 0

    def test_path_rename_collision_and_cli_consistency(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            inp = tmp_path / "in"
            out = tmp_path / "out"
            inp.mkdir()
            (inp / "Discharge_Summary_Kiran_Rao_UHID-8811.txt").write_text(
                "Patient Name: Kiran Rao\nUHID: UHID-8811\nDiagnosis: Viral fever\n",
                encoding="utf-8",
            )
            (inp / "9876543210_report_01.json").write_text(
                json.dumps({
                    "_export_meta": {"source_path": "exports/9876543210_report_01.json", "hospital": "City"},
                    "patient": {"name": "Kiran Rao"},
                    "results": [{"test": "Hb", "value": 13.2}],
                }),
                encoding="utf-8",
            )

            res = subprocess.run(
                [sys.executable, "main.py", "--input", str(inp), "--output", str(out)],
                cwd=Path(__file__).resolve().parent.parent,
                capture_output=True,
                text=True,
                check=True,
            )
            self.assertIn("sanitized 2", res.stdout)

            report = json.loads((out / "report.json").read_text(encoding="utf-8"))
            records = [json.loads(line) for line in (out / "records.jsonl").read_text(encoding="utf-8").splitlines()]
            report_outputs = sorted(e["output"] for e in report["files"])
            record_files = sorted({r["file"] for r in records})
            self.assertEqual(report_outputs, record_files)

            # Verify the synthetic identifier does not appear in any generated artifact
            for artifact in out.rglob("*"):
                if artifact.is_file():
                    content = artifact.read_text(encoding="utf-8")
                    self.assertNotIn("Kiran Rao", content)
                    self.assertNotIn("UHID-8811", content)
                    self.assertNotIn("9876543210", content)

    def test_sanitize_rel_path_collision(self):
        used = {"doc_abc.txt"}
        # Force a direct collision by checking two calls with identical normalized stem
        p1 = main.sanitize_rel_path("9876543210_a.txt", used)
        used2 = {p1}
        # Simulate another file hashing to the same name by pre-populating used2
        p2 = main.sanitize_rel_path("9876543210_a.txt", used2)
        self.assertNotEqual(p1, p2)
        self.assertTrue(p2.endswith("_2.txt"))

    def test_json_key_collision_and_malformed_attachment(self):
        valid_b64 = base64.b64encode(b"Patient Name: Asha Devi\nDiagnosis: Cough\n").decode("ascii")
        payload = {
            "by_name": {
                "Asha Devi": "P1",
                "Meena Kumari": "P2",
            },
            "attachment_ok": {"contentType": "text/plain", "data": valid_b64},
            "attachment_bad": {"contentType": "text/plain", "data": "!!!not-base64!!!"},
        }
        out = json.loads(main.process_json(json.dumps(payload), "doc.json", []))
        self.assertEqual(sorted(out["by_name"].keys()), ["[PATIENT_NAME]", "[PATIENT_NAME]_2"])
        decoded_ok = base64.b64decode(out["attachment_ok"]["data"]).decode("utf-8")
        self.assertIn("[PATIENT_NAME]", decoded_ok)
        self.assertIn("Diagnosis: Cough", decoded_ok)
        self.assertNotIn("Asha Devi", decoded_ok)
        self.assertEqual(out["attachment_bad"]["data"], "[MALFORMED_ATTACHMENT]")


if __name__ == "__main__":
    unittest.main()
