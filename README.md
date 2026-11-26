# Secret Wards — Offline Clinical De-Identification & Patient Linkage CLI

An offline Python 3.10+ (standard-library-only) CLI that de-identifies heterogeneous synthetic hospital exports (`.csv`, `.tsv`, `.json`, FHIR R4 `Bundle`, `.txt`) while preserving clinical values and conservatively linking records belonging to the same patient.

## Architecture Overview

`main.py` runs a deterministic two-pass pipeline (`run_pipeline`):

1. **Parse & Decode (`decode`)**: Walks `--input` in sorted order, hashes input bytes (`input_sha256`), decodes UTF-8/UTF-8-BOM/UTF-16/cp1252 (stripping leading `\ufeff`), and quarantines unsupported, empty, undecodable, null-byte, deeply nested, or invalid FHIR files.
2. **Extract Identity Evidence (`extract_*`)**: Captures `RecordEvidence` (normalized names, hospital-scoped MRNs/UHIDs, Aadhaar, ABHA, phones, emails, DOB, sex) into memory **before** redaction destroys it.
3. **Conservative Linkage (`resolve_patient_groups`)**: Uses inverted buckets (capping large phone/email buckets) and group-level conflict checks (blocking disjoint DOBs, sexes, national IDs, same-issuer MRNs, and same-script disjoint names) to prevent weak bridges and homonym false merges.
4. **Redaction & Privacy Layer (`clean_text`, `clean_value`, `sanitize_fhir_bundle`)**:
   - Column- and context-aware redaction across English, Hindi (Devanagari), and Hinglish, preserving clinician names (`Dr.`, `Consultant`, `ref_doctor`, `Practitioner`) and medical shorthand (`C/O`, `H/O`, doses, vitals, lab numbers).
   - Non-content channel sanitization for PII-bearing filenames, CSV headers, JSON keys, `_export_meta`, and bounded `text/*`/`application/json` Base64 attachments.
   - Keyed HMAC-SHA256 pseudonyms (`PSN-XXXXXX`), per-patient date shifting (`shift_date`, preserving stay intervals), 5-year `age_band()`, and fine-grained address/DOB redaction.
5. **Export & Reconciliation**: Writes UTF-8 outputs to `sanitized/`, `records.jsonl`, and `report.json` with verified counts.

## Setup & Running

No external packages are required (`requirements.txt` is standard-library-only). Provide `RAKSHA_SECRET` via environment variable (never written to outputs or logs).

**Linux / macOS (verified in WSL Python 3.14):**
```bash
RAKSHA_SECRET=practice python3 main.py --input ../Secret-Wards-ToolKit-main/dev/input --output out/run1
```

**Windows PowerShell (verified in Python 3.14):**
```powershell
$env:RAKSHA_SECRET = "practice"
py -3 main.py --input ..\Secret-Wards-ToolKit-main\dev\input --output out\run1
```

## Output Artifacts

- `sanitized/` — De-identified mirror of the input tree (PII filenames deterministically renamed; CSV/TSV delimiters and JSON types preserved; FHIR R4 internal references remapped).
- `report.json` — `raksha-report/1` processing report with `input_sha256`, `sanitized`/`quarantined` status, reconciled counts, timing, and peak RSS.
- `records.jsonl` — One JSON object per patient-bearing record (`file`, `loc`, `patient` `PSN-...` or `null`, optional `status`).

## Demo

See [demo/README.md](demo/README.md) for a self-contained fictional walkthrough demonstrating cross-file linkage, ambiguous-record abstention, and preserved stay intervals.

## Known Limitations

- Measured on the practice `dev/input` dataset: `688/3,230` (`21.3%`) identifier mentions remain visible (primarily unlabeled prose, `hinglish`, `base64`, `key`, `metadata`, and `filename` channels), with `4/4` practice canaries still detected.
- Linkage prioritizes zero wrong merges (`precision 1.00`, `recall 0.17`, `F0.5 0.51`, `0` wrong merges on `dev/input`); parent-owned ordinary JSON lab results (`/results/i`) abstain (`patient: null`) to avoid unbacked consistency claims.
- FHIR validation verifies Bundle structure and internal `urn:uuid:`, `Resource/id`, and `#contained` reference resolution, not full external FHIR R4 schema compliance.
- A passing contract check does **not** establish privacy or clinical deployment readiness.
