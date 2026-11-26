import json
import os
import tempfile
import unittest
from pathlib import Path

import main


def _sample_bundle(pat_id="pat-1", obs_ref="urn:uuid:11111111-1111-4111-8111-111111111111", extra_patient=False):
    entries = [
        {
            "fullUrl": "urn:uuid:11111111-1111-4111-8111-111111111111",
            "resource": {
                "resourceType": "Patient",
                "id": pat_id,
                "identifier": [{"system": "http://hospital.example/uhid", "value": "SNJ-901"}],
                "name": [{"text": "Asha Devi", "family": "Devi", "given": ["Asha"]}],
                "telecom": [{"system": "phone", "value": "9876543210"}],
                "birthDate": "1984-06-15",
                "gender": "female",
                "address": [{"line": ["12 MG Road"], "district": "Lucknow", "postalCode": "226001"}],
                "text": {"status": "generated", "div": "<div>Asha Devi (SNJ-901)</div>"},
            },
        },
        {
            "fullUrl": "urn:uuid:22222222-2222-4222-8222-222222222222",
            "resource": {
                "resourceType": "Practitioner",
                "id": "prac-1",
                "name": [{"text": "Dr. Vikram Sen"}],
            },
        },
        {
            "fullUrl": "urn:uuid:33333333-3333-4333-8333-333333333333",
            "resource": {
                "resourceType": "Organization",
                "id": "org-1",
                "name": "Sanjeevani Hospital",
            },
        },
        {
            "fullUrl": "urn:uuid:44444444-4444-4444-8444-444444444444",
            "resource": {
                "resourceType": "Observation",
                "id": "obs-1",
                "status": "final",
                "contained": [{"resourceType": "Specimen", "id": "spec-1"}],
                "specimen": {"reference": "#spec-1"},
                "subject": {"reference": obs_ref, "display": "Asha Devi"},
                "performer": [{"reference": "Practitioner/prac-1"}],
                "effectiveDateTime": "2026-04-01T10:30:00Z",
                "valueQuantity": {"value": 13.4, "unit": "g/dL"},
                "note": [{"text": "Ref: http://loinc.org/718-7"}],
            },
        },
    ]
    if extra_patient:
        entries.append({
            "fullUrl": "urn:uuid:55555555-5555-4555-8555-555555555555",
            "resource": {"resourceType": "Patient", "id": "pat-2", "name": [{"text": "Rohan Das"}]},
        })
    return {"resourceType": "Bundle", "type": "document", "entry": entries}


class FhirPhase6Tests(unittest.TestCase):
    def setUp(self):
        self._old = os.environ.get("RAKSHA_SECRET")
        os.environ["RAKSHA_SECRET"] = "fhir-secret"

    def tearDown(self):
        if self._old is None:
            os.environ.pop("RAKSHA_SECRET", None)
        else:
            os.environ["RAKSHA_SECRET"] = self._old

    def test_fhir_bundle_sanitization_references_and_cli_linkage(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            inp, out = tmp_path / "in", tmp_path / "out"
            inp.mkdir()
            (inp / "sanjeevani_bundle.json").write_text(json.dumps(_sample_bundle()), encoding="utf-8")
            (inp / "sanjeevani_reg.csv").write_text(
                "uhid,patient_name,dob,sex\nSNJ-901,Asha Devi,1984-06-15,F\n",
                encoding="utf-8",
            )

            rc, _ = main.run_pipeline(inp, out)
            self.assertEqual(rc, 0)

            recs = {r["file"]: r for r in (json.loads(l) for l in (out / "records.jsonl").read_text(encoding="utf-8").splitlines())}
            psn = recs["sanitized/sanjeevani_bundle.json"]["patient"]
            self.assertIsNotNone(psn)
            self.assertEqual(psn, recs["sanitized/sanjeevani_reg.csv"]["patient"])

            b = json.loads((out / "sanitized/sanjeevani_bundle.json").read_text(encoding="utf-8"))
            main._validate_fhir_bundle(b)
            pat = b["entry"][0]["resource"]
            prac = b["entry"][1]["resource"]
            obs = b["entry"][3]["resource"]

            self.assertEqual(pat["identifier"][0]["value"], psn)
            self.assertEqual(pat["name"][0]["text"], "[PATIENT_NAME]")
            self.assertNotIn("birthDate", pat)
            self.assertEqual(pat["address"][0]["district"], "Lucknow")
            self.assertEqual(pat["address"][0]["postalCode"], "[PIN]")
            self.assertNotIn("Asha Devi", pat["text"]["div"])
            self.assertEqual(prac["name"][0]["text"], "Dr. Vikram Sen")
            self.assertEqual(obs["valueQuantity"]["value"], 13.4)
            self.assertEqual(obs["subject"]["reference"], b["entry"][0]["fullUrl"])
            self.assertEqual(obs["subject"]["display"], psn)
            self.assertEqual(obs["specimen"]["reference"], "#spec-1")
            self.assertEqual(obs["performer"][0]["reference"], f"Practitioner/{prac['id']}")

    def test_multi_patient_bundle_abstains_and_unresolved_ref_quarantines(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            inp, out = tmp_path / "in", tmp_path / "out"
            inp.mkdir()
            (inp / "multi.json").write_text(json.dumps(_sample_bundle(extra_patient=True)), encoding="utf-8")
            (inp / "broken.json").write_text(
                json.dumps(_sample_bundle(obs_ref="urn:uuid:99999999-9999-4999-8999-999999999999")),
                encoding="utf-8",
            )

            main.run_pipeline(inp, out)
            rep = json.loads((out / "report.json").read_text(encoding="utf-8"))
            by_idx = {e["status"]: e for e in rep["files"]}
            self.assertIn("sanitized", by_idx)
            self.assertIn("quarantined", by_idx)
            self.assertEqual(by_idx["quarantined"]["reason"], "invalid_fhir_bundle")
            self.assertFalse((out / "sanitized/broken.json").exists())

            recs = [json.loads(l) for l in (out / "records.jsonl").read_text(encoding="utf-8").splitlines()]
            self.assertEqual(len(recs), 1)
            self.assertIsNone(recs[0]["patient"])


if __name__ == "__main__":
    unittest.main()
