import json
import tempfile
import unittest
from pathlib import Path

import main


class LinkagePhase4Tests(unittest.TestCase):
    def setUp(self):
        main.Stats.identifiers = 0
        main.Stats.records = 0
        main.Stats.linked = 0

    def test_cross_script_match_with_scoped_mrn(self):
        ev1 = main.extract_csv_evidences(
            "uhid,patient_name,dob,sex\n00123,Asha Devi,1985-04-12,F\n",
            ",",
            "sanjeevani_reg.csv",
        )[0]
        ev2 = main.extract_txt_evidence(
            "मरीज़ का नाम: आशा देवी\nयूएचआईडी: 00123\nDiagnosis: Fever\n",
            "sanjeevani_note.txt",
        )
        groups = main.resolve_patient_groups([ev1, ev2])
        self.assertIsNotNone(groups[ev1.rec_key])
        self.assertEqual(groups[ev1.rec_key], groups[ev2.rec_key])

    def test_same_local_mrn_different_hospitals_and_unknown_issuer(self):
        ev_a = main.extract_csv_evidences("uhid,patient_name\n00123,Asha Devi\n", ",", "arogya_reg.csv")[0]
        ev_b = main.extract_csv_evidences("uhid,patient_name\n00123,Asha Devi\n", ",", "sanjeevani_reg.csv")[0]
        ev_u1 = main.extract_csv_evidences("uhid,patient_name\n00123,Asha Devi\n", ",", "lab_one.csv")[0]
        ev_u2 = main.extract_csv_evidences("uhid,patient_name\n00123,Asha Devi\n", ",", "lab_two.csv")[0]
        groups = main.resolve_patient_groups([ev_a, ev_b, ev_u1, ev_u2])
        self.assertTrue(all(v is None for v in groups.values()))

    def test_same_name_or_shared_phone_abstain(self):
        ev_n1 = main.extract_csv_evidences("patient_name\nRohan Das\n", ",", "a.csv")[0]
        ev_n2 = main.extract_csv_evidences("patient_name\nRohan Das\n", ",", "b.csv")[0]
        ev_p1 = main.extract_csv_evidences("patient_name,phone,dob\nMeera Nair,9876543210,1982-01-01\n", ",", "c.csv")[0]
        ev_p2 = main.extract_csv_evidences("patient_name,phone,dob\nMeera Nair,9876543210,1994-06-15\n", ",", "d.csv")[0]
        ev_p3 = main.extract_csv_evidences("patient_name,phone\nSuresh Nair,9876543210\n", ",", "e.csv")[0]
        groups = main.resolve_patient_groups([ev_n1, ev_n2, ev_p1, ev_p2, ev_p3])
        self.assertTrue(all(v is None for v in groups.values()))

    def test_ambiguous_fragment_and_weak_bridge_blocked(self):
        ev_frag = main.extract_txt_evidence("Mobile: 9123456789\n", "frag.txt")
        ev_g1 = main.extract_csv_evidences(
            "uhid,patient_name,phone,dob,sex\nSNJ-1,Kavita Rao,9988776655,1980-02-02,F\n",
            ",",
            "sanjeevani_1.csv",
        )[0]
        ev_g2 = main.extract_csv_evidences(
            "uhid,patient_name,phone,dob,sex\nSNJ-2,Kavita Rao,9988776655,1991-09-09,F\n",
            ",",
            "sanjeevani_2.csv",
        )[0]
        # Bridge has phone + name + sex matching both, but no DOB; group conflict check must block merging G1 & G2
        ev_bridge = main.extract_csv_evidences(
            "patient_name,phone,sex\nKavita Rao,9988776655,F\n",
            ",",
            "opd_bridge.csv",
        )[0]
        groups = main.resolve_patient_groups([ev_frag, ev_g1, ev_g2, ev_bridge])
        self.assertIsNone(groups[ev_frag.rec_key])
        self.assertNotEqual(groups[ev_g1.rec_key], groups[ev_g2.rec_key])

    def test_deterministic_under_reordered_inputs(self):
        evs = [
            main.extract_csv_evidences("uhid,patient_name\nSNJ-10,Neha Roy\n", ",", "sanjeevani_a.csv")[0],
            main.extract_txt_evidence("Patient Name: Neha Roy\nUHID: SNJ-10\n", "sanjeevani_b.txt"),
            main.extract_csv_evidences("uhid,patient_name\nJJH-20,Vikram Sen\n", ",", "jeevanjyoti_a.csv")[0],
            main.extract_txt_evidence("Patient Name: Vikram Sen\nUHID: JJH-20\n", "jeevanjyoti_b.txt"),
        ]
        g_fwd = main.resolve_patient_groups(evs)
        g_rev = main.resolve_patient_groups(list(reversed(evs)))
        self.assertEqual(g_fwd, g_rev)

    def test_cli_pipeline_integration_across_formats(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            inp = tmp_path / "in"
            out = tmp_path / "out"
            inp.mkdir()
            (inp / "sanjeevani_reg.csv").write_text(
                "uhid,patient_name,aadhaar\nSNJ-555,Priya Sharma,445566778899\n",
                encoding="utf-8",
            )
            (inp / "lab_report.json").write_text(
                json.dumps({
                    "_export_meta": {"hospital": "Sanjeevani"},
                    "patient": {"name": "Priya Sharma", "hospital_uhid": "SNJ-555"},
                    "results": [{"test": "Hb", "value": 12.1}],
                }),
                encoding="utf-8",
            )
            (inp / "sanjeevani_note.txt").write_text(
                "मरीज़ का नाम: प्रिया शर्मा\nAadhaar: 4455 6677 8899\n",
                encoding="utf-8",
            )
            (inp / "other_person.txt").write_text(
                "Patient Name: Priya Sharma\n",
                encoding="utf-8",
            )

            rc, groups = main.run_pipeline(inp, out)
            self.assertEqual(rc, 0)

            # CSV, JSON, and TXT for Priya Sharma (SNJ-555 / Aadhaar) share one internal group
            g_csv = groups[("sanjeevani_reg.csv", "row:0")]
            g_json = groups[("lab_report.json", "/results/0")]
            g_txt = groups[("sanjeevani_note.txt", "doc")]
            self.assertIsNotNone(g_csv)
            self.assertEqual(g_csv, g_json)
            self.assertEqual(g_csv, g_txt)
            # Ambiguous homonym abstains
            self.assertIsNone(groups[("other_person.txt", "doc")])

            # Phase 5 exports PSNs for linked CSV/TXT records; ambiguous homonym stays None
            recs = {r["file"]: r["patient"] for r in (json.loads(line) for line in (out / "records.jsonl").read_text(encoding="utf-8").splitlines())}
            self.assertIsNotNone(recs["sanitized/sanjeevani_reg.csv"])
            self.assertEqual(recs["sanitized/sanjeevani_reg.csv"], recs["sanitized/sanjeevani_note.txt"])
            self.assertIsNone(recs["sanitized/other_person.txt"])


if __name__ == "__main__":
    unittest.main()
