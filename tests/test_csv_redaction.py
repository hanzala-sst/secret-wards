import csv
import io
import unittest

import main


class CsvRedactionTests(unittest.TestCase):
    def setUp(self):
        main.Stats.identifiers = 0
        main.Stats.records = 0
        main.Stats.linked = 0

    def test_csv_column_classification_and_preservation(self):
        csv_text = (
            "uhid,Patient's Name,ref_doctor,Name,ID,clinical_note\n"
            'UH-9001,Asha Verma,Asha Verma,Ward-A,S-12,"BP 120/80, HR 72"\n'
            'MRN-442,"",Dr. Kabir Rao,Ward-B,S-13,"Metformin 500 mg, BD"\n'
            "[MRN],[PATIENT_NAME],Dr. Meera Nair,Ward-C,S-14,Normal\n"
        )
        records = []
        out = main.process_csv(csv_text, ",", "ward/sample.csv", records)
        rows = list(csv.reader(io.StringIO(out, newline=""), delimiter=","))

        # Original header preserved verbatim
        self.assertEqual(
            rows[0],
            ["uhid", "Patient's Name", "ref_doctor", "Name", "ID", "clinical_note"],
        )
        # Row 0: patient redacted, clinician with same name preserved, ambiguous Name/ID preserved, quoted comma preserved
        self.assertEqual(
            rows[1],
            ["[MRN]", "[PATIENT_NAME]", "Asha Verma", "Ward-A", "S-12", "BP 120/80, HR 72"],
        )
        # Row 1: blank patient name preserved as blank
        self.assertEqual(
            rows[2],
            ["[MRN]", "", "Dr. Kabir Rao", "Ward-B", "S-13", "Metformin 500 mg, BD"],
        )
        # Row 2: existing markers preserved without double-counting
        self.assertEqual(
            rows[3],
            ["[MRN]", "[PATIENT_NAME]", "Dr. Meera Nair", "Ward-C", "S-14", "Normal"],
        )
        # 2 populated cells in row 0 + 1 populated cell in row 1 = 3 identifiers
        self.assertEqual(main.Stats.identifiers, 3)
        self.assertEqual([r["loc"] for r in records], ["row:0", "row:1", "row:2"])

    def test_tsv_hindi_and_unambiguous_headers(self):
        tsv_text = (
            "रोगी का नाम\tअस्पताल आईडी\tsample_id\tresult\n"
            "रमेश कुमार\tHSP-778\tSMP-01\tHbA1c 6.4%\n"
        )
        records = []
        out = main.process_csv(tsv_text, "\t", "lab/hindi.tsv", records)
        rows = list(csv.reader(io.StringIO(out, newline=""), delimiter="\t"))

        self.assertEqual(rows[0], ["रोगी का नाम", "अस्पताल आईडी", "sample_id", "result"])
        self.assertEqual(rows[1], ["[PATIENT_NAME]", "[MRN]", "SMP-01", "HbA1c 6.4%"])
        self.assertEqual(main.Stats.identifiers, 2)
        self.assertEqual(records, [{"file": "sanitized/lab/hindi.tsv", "loc": "row:0", "patient": None}])


if __name__ == "__main__":
    unittest.main()
