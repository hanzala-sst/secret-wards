import json
import unittest

import main


class TextAndJsonRedactionTests(unittest.TestCase):
    def setUp(self):
        main.Stats.identifiers = 0
        main.Stats.records = 0
        main.Stats.linked = 0

    def test_txt_hindi_label_clinician_and_vital_preservation(self):
        note = (
            "मरीज़ का नाम: आशा देवी | BP 120/80, Metformin 500 mg BD\n"
            "पंजीकरण सं.: HSP-2041\n"
            "Consultant: Dr. आशा देवी\n"
            "Referred by: Dr. Vikram Sen\n"
            "Patient S/O Mohan Lal C/O fever and cough\n"
        )
        records = []
        out = main.process_text(note, "notes/case1.txt", records)

        self.assertIn("मरीज़ का नाम: [PATIENT_NAME] | BP 120/80, Metformin 500 mg BD", out)
        self.assertIn("पंजीकरण सं.: [MRN]", out)
        self.assertIn("Consultant: Dr. आशा देवी", out)
        self.assertIn("Referred by: Dr. Vikram Sen", out)
        self.assertIn("Patient S/O [RELATIVE_NAME] C/O fever and cough", out)
        self.assertEqual(main.Stats.identifiers, 3)
        self.assertEqual(records, [{"file": "sanitized/notes/case1.txt", "loc": "doc", "patient": None}])

    def test_txt_english_same_name_patient_and_clinician(self):
        note = (
            "Patient Name: Priya Nair, BP 118/76\n"
            "UHID: UHID-99012\n"
            "Attendant: Suresh Nair (husband)\n"
            "Consultant: Priya Nair\n"
        )
        out = main.process_text(note, "notes/case2.txt", [])

        self.assertIn("Patient Name: [PATIENT_NAME], BP 118/76", out)
        self.assertIn("UHID: [MRN]", out)
        self.assertIn("Attendant: [RELATIVE_NAME] (husband)", out)
        self.assertIn("Consultant: Priya Nair", out)

    def test_ordinary_json_nested_patient_and_numeric_values(self):
        payload = {
            "report_type": "biochemistry",
            "patient": {
                "name": "Rohan Das",
                "hospital_uhid": "UH-5512",
                "age": 48,
            },
            "referred_by": "Dr. Rohan Das",
            "results": [
                {"test": "HbA1c", "value": 6.8, "unit": "%"},
                {"test": "Glucose", "value": 142, "unit": "mg/dL"},
            ],
            "remarks": "Patient Name: Rohan Das | C/O fatigue",
        }
        records = []
        out_str = main.process_json(json.dumps(payload), "lab/report_01.json", records)
        out = json.loads(out_str)

        self.assertEqual(out["patient"]["name"], "[PATIENT_NAME]")
        self.assertEqual(out["patient"]["hospital_uhid"], "[MRN]")
        self.assertEqual(out["patient"]["age"], 48)
        self.assertIsInstance(out["patient"]["age"], int)
        self.assertEqual(out["referred_by"], "Dr. Rohan Das")
        self.assertEqual(out["results"][0]["value"], 6.8)
        self.assertIsInstance(out["results"][0]["value"], float)
        self.assertEqual(out["results"][1]["value"], 142)
        self.assertEqual(out["remarks"], "Patient Name: [PATIENT_NAME] | C/O fatigue")
        self.assertEqual(
            records,
            [
                {"file": "sanitized/lab/report_01.json", "loc": "/results/0", "patient": None},
                {"file": "sanitized/lab/report_01.json", "loc": "/results/1", "patient": None},
            ],
        )


if __name__ == "__main__":
    unittest.main()
