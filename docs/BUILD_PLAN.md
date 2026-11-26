# Secret Wards Build Plan

## Current Starter Behavior vs. Target Architecture

### Current Starter (`main.py` at `4df7460`)
The starter is a contract-compliant skeleton (`CONTRACT OK`) with minimal regex redaction and no linkage:
1. **CLI & Discovery (`main`)**: Walks `--input` in sorted order, hashes bytes (`input_sha256`), filters extensions (`.csv`, `.tsv`, `.json`, `.txt`), rejects empty files, and calls `decode(raw)` (UTF-8-BOM, UTF-16, UTF-8, cp1252).
2. **CSV/TSV (`process_csv`)**: Splits `header` and `body`, writes `header` verbatim, calls `link_records(delimiter.join(row))` (stub returning `None`), runs `clean_text(c)` per cell, and appends `row:N` entries to `records.jsonl` without injecting `patient` into the row.
3. **JSON & Text (`process_json`, `process_text`)**: Runs `clean_value` / `clean_text` (5 regexes: `PHONE`, `AADHAAR`, `EMAIL`, `PAN`, `NAME` after `name:`). Does not validate FHIR R4 references or inspect base64/metadata.
4. **Export (`main`)**: Writes UTF-8 to `sanitized/<rel>` (no filename PII renaming), quarantines parse/decode errors, filters `records.jsonl` to exported files, and writes `report.json`.
5. **Unused helpers**: `pseudonym()`, `date_shift_days()`, `shift_date()`, `age_band()`, and `config/policy.yaml` (`min_group_size`) exist but are not wired into the pipeline.

### Target Pipeline Architecture
```text
parse ─▶ extract identifier evidence & mark sensitive fields ─▶ resolve identity internally ─▶ apply redaction & privacy policy ─▶ export
```
- **Evidence before redaction**: Identity evidence (names, phones, IDs, relatives, DOB/age, addresses) must be extracted from parsed records **before** redaction/generalization destroys it.
- **Safe abstention**: Export and redaction must succeed cleanly even when linkage abstains (`patient: null`).
- **Thin vertical slice first**: Validate an end-to-end slice (detection → linkage → pseudonym injection → export) on CSV/TSV before expanding to all formats and edge cases.
- **Early held-out cases**: Create small held-out synthetic test cases early (outside `dev/` truth) to catch regressions before Phase 7.
- **Adaptability**: Keep module boundaries flexible where hidden-dataset evidence is still incomplete.

---

## Eight-Phase Plan

### Phase 1: Baseline and Handoff
- **Deliverable**: Verified starter baseline on `dev/input`, `AGENTS.md`, `docs/BUILD_PLAN.md`, and `docs/IMPLEMENTATION_LOG.md`.
- **Dependency**: None.
- **Acceptance check**: `validate_output.py` prints `CONTRACT OK`; `check_dev.py --show 0` baseline metrics recorded.

### Phase 2: Structured Detection (CSV/TSV Names & Hospital IDs) — Verified
- **Deliverable**: Column-aware detection and redaction for CSV/TSV patient names, MRNs, and structured PII columns (handling renamed/variant headers), plus early held-out synthetic unit cases.
- **Dependency**: Phase 1.
- **Acceptance check**: Targeted unit tests pass; `validate_output.py` prints `CONTRACT OK`; `check_dev.py` shows major drop in CSV/TSV `PATIENT_NAME` and `MRN` leaks with medical values preserved.

### Phase 3A: Contextual Text & Ordinary JSON Record Content — Verified
- **Deliverable**: Context-aware PII detection for TXT notes and ordinary (non-FHIR) JSON record content (English/Hindi/Hinglish patient labels, relative labels and `S/O`/`D/O`/`W/O` markers, hospital IDs, clinician-name and `C/O`/`H/O` meaning-trap preservation), keeping span extraction separate from replacement for Phase 4.
- **Dependency**: Phase 2.
- **Acceptance check**: Targeted TXT/JSON and CSV/TSV tests pass; `validate_output.py` prints `CONTRACT OK`; `PATIENT_NAME` and `MRN` leaks drop; `4,855/4,855` medical values preserved; `0` raw copies.

### Phase 3B: Non-Content Leak Channels & Remaining Text/Channel Gaps — Verified (Partial Canary Target)
- **Deliverable**: Coverage of filenames, CSV headers, JSON keys, metadata, and base64/embedded payloads, plus remaining Hinglish/address/DOB/canary leaks; `0/4` canaries.
- **Dependency**: Phase 3A.
- **Acceptance check**: Targeted tests for non-content channels pass; `CONTRACT OK`; `check_dev.py` shows `0/4` canaries and steep reduction across `by language` and `by hiding place` without dropping medical values. *(Phase 3B reduced all 5 non-content channels and kept `4,855/4,855` medical values with `CONTRACT OK`; `4/4` canaries remain in unlabeled prose, address/DOB fields, or FHIR Bundles deferred to Phases 5–6.)*

### Phase 4: Cross-File Linkage — Verified
- **Deliverable**: Multi-pass internal identity resolution (`extract` → blocking/indexed candidates → fuzzy/phonetic/cross-script scoring → conflict checks to prevent homonym/transitive false merges) across CSV, TSV, JSON, and TXT.
- **Dependency**: Phase 2 (evidence extraction), Phase 3 (cross-script/contextual evidence).
- **Acceptance check**: Internal grouping unit tests (homonyms, fragmented records, cross-script, weak bridges, reordered inputs, CLI integration) pass, verifying internal cluster precision/recall before export injection.

### Phase 5: Keyed Pseudonyms & Quasi-Identifier Transformations — Verified
- **Deliverable**: Write `PSN-...` pseudonyms into both `records.jsonl` and the exported records (CSV columns, JSON fields, text headers); wire per-patient `shift_date()`, `age_band()`, location generalization, and rare-group suppression (`min_group_size`) with accurate `records_generalized` / `records_suppressed` accounting.
- **Dependency**: Phase 4.
- **Acceptance check**: Exported linkage verified through `check_dev.py` (`precision 1.00`, `recall 0.15`, `F0.5 0.48`, `0` wrong merges), same-secret/different-secret tests pass, `CONTRACT OK`, and `4,855/4,855` medical values remain intact. *(Coverage gap: JSON list items whose parent holds the patient object, e.g. `/results/i`, and FHIR Bundles keep `patient: null`.)*

### Phase 6: Format & Export Hardening (FHIR & Quarantine) — Verified
- **Deliverable**: Valid FHIR R4 Bundle sanitization (preserving resource structure and resolving internal `urn:uuid:` / `Resource/id` / `#contained` references after deterministic remapping), deep-JSON/null-byte/malformed-Bundle quarantine hardening, determinism verification, and `report.json` count reconciliation.
- **Dependency**: Phase 5.
- **Acceptance check**: Two identical-secret runs are byte-identical in `sanitized/` and `records.jsonl`; FHIR Bundle structural/reference tests pass; `CONTRACT OK`; `4,855/4,855` clinical values kept; `0` raw copies flagged. *(Note: `validate_output.py` / `check_dev.py` do not run a full external FHIR R4 schema validator; internal Bundle structure and reference integrity are verified by `_validate_fhir_bundle` and unit tests.)*

### Phase 7: Held-Out Evaluation & Targeted Fixes — Verified (Partial Privacy Target)
- **Deliverable**: Synthetic acceptance & stress suite (`tests/test_acceptance_7.py`) plus two bounded fixes: (1) Hinglish relative labels, `AADHAAR_MASKED`, and `INSURANCE_ID` (`pmjay_id`, `policy_no`, `insurance_id`, `payer_pan`) detection; (2) `decode()` leading `\ufeff` normalization for UTF-16/BOM text.
- **Dependency**: Phase 6.
- **Acceptance check**: `24/24` tests pass (including 500-row stress test); `CONTRACT OK`; `4,855/4,855` clinical values kept; `0` raw copies; `0` wrong merges; `AADHAAR_MASKED` `0/16` and `INSURANCE_ID` `0/22`. *(Partial target: `4/4` canaries and `688/3,230` leaks remain in unlabeled prose, `hinglish`, `base64`, `metadata`, `key`, and `filename` channels; parent-owned JSON `/results/i` remains `patient: null` due to lacking an in-item identity field.)*

### Phase 8: Submission Validation, Brief & Demo — Verified
- **Deliverable**: Updated `raksha.toml` (`name = "secret-wards"`, `run = "python3 main.py --input {input} --output {output}"`), `README.md` (460 words), two-page A4 brief (`docs/brief.pdf`, `2` pages), runnable fictional demo (`demo/`), and `check_submission.py --run` verification in WSL Linux on a clean candidate tree.
- **Dependency**: Phase 7.
- **Acceptance check**: `24/24` unit tests pass; `validate_output.py` prints `CONTRACT OK`; `check_submission.py --run` in WSL prints `READY TO SUBMIT` (`0` failures, `0` warnings). *(Local candidate verified; GitHub commit/push and team-member names in brief remain for the team.)*
