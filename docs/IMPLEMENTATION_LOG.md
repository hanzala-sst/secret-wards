# Implementation Log

## Phase 1: Baseline and Handoff — Verified

- **Starting commit**: `4df7460` (`Set up Secret Wards starter baseline`)
- **Files changed**:
  - `AGENTS.md` (created) — resume instructions, run/check commands, verification rules, durable contracts.
  - `docs/BUILD_PLAN.md` (created) — starter trace vs. target pipeline architecture and 8-phase roadmap.
  - `docs/IMPLEMENTATION_LOG.md` (created) — Phase 1 baseline record and handoff state.

### Commands Run (Windows PowerShell, `secret-wards/`)
```powershell
$env:RAKSHA_SECRET="practice"
py -3 main.py --input ..\Secret-Wards-ToolKit-main\dev\input --output out\baseline_phase1
py -3 ..\Secret-Wards-ToolKit-main\validate_output.py --input ..\Secret-Wards-ToolKit-main\dev\input --output out\baseline_phase1
py -3 ..\Secret-Wards-ToolKit-main\check_dev.py --output out\baseline_phase1 --show 0
```

### Measured Baseline (`out/baseline_phase1`)
- **Starter stdout**: `files 200 sanitized 195 quarantined 5 records 823`
- **Contract validator**: `CONTRACT OK`
- **Practice checker (`check_dev.py --show 0`)**:
  - Personal data leaked: `2718 / 3230` (`84.1%`)
    - Top leaks: `PATIENT_NAME` `911/962` (`94.7%`), `MRN` `817/850` (`96.1%`), `RELATIVE_NAME` `232/232` (`100.0%`), `VILLAGE` `150/150` (`100.0%`), `PIN` `136/136` (`100.0%`), `HOUSE` `136/136` (`100.0%`), `DOB` `111/111` (`100.0%`), `LOCALITY` `103/103` (`100.0%`), `LANDMARK` `64/64` (`100.0%`), `PHONE` `25/308` (`8.1%`), `AADHAAR_MASKED` `16/16` (`100.0%`), `INSURANCE_ID` `15/22` (`68.2%`), `AADHAAR` `2/71` (`2.8%`), `ABHA_NUMBER` `0/46`, `EMAIL` `0/1`, `PAN` `0/22`
    - By language: `latin 82.8%`, `deva 100.0%`, `hinglish 100.0%`
    - By hiding place: `content 83.5%`, `filename 100.0%`, `base64 100.0%`, `metadata 100.0%`, `key 100.0%`, `header 100.0%`
  - Canaries found: `4 / 4`
  - Medical values kept: `4855 / 4855` (`100.0%`)
  - Patient linking: `precision 0.00, recall 0.00, F0.5 0.00` (wrong merges: `0`)
  - Raw copies flagged: `0`
- **Comparison to reference**: Matches all expected Phase 1 reference numbers.

### Key Decisions
- Keep Phase 1 strictly documentation-only (zero product changes to `main.py` or config).
- Adopt a 5-stage internal pipeline (`parse -> extract evidence -> resolve identity -> redact & apply policy -> export`) so identity evidence is captured before redaction destroys it and export remains safe when linkage abstains.
- Store all test outputs under ignored `out/` subdirectories.

### Remaining Issues & Starter Limitations
- **Regex-only detection (`clean_text`)**: Only 5 regexes run; no column awareness, no Devanagari/Hinglish handling, no non-content channel redaction (filenames in `main()`, CSV headers in `process_csv()`, metadata/base64).
- **No linkage or pseudonym injection**: `link_records()` returns `None`; `process_csv()`, `process_json()`, and `process_text()` do not write `PSN-...` into exported records.
- **Unwired privacy policy**: `date_shift_days()`, `shift_date()`, `age_band()`, and `min_group_size` in `config/policy.yaml` are unused.
- **FHIR & runtime edge cases**: `process_json()` does not maintain FHIR R4 Bundle reference integrity; `Stats` uses class-level mutable globals; `peak_rss_mb()` returns `0.0` on Windows (works on Linux `resource`).

### Next Task
- **Phase 2**: Implement structured CSV/TSV detection (starting with patient names and hospital IDs/MRNs, with column-header awareness) and add early held-out synthetic unit tests.

---

## Phase 2: Structured Detection (CSV/TSV Names & Hospital IDs) — Verified

- **Starting commit**: `4df7460` (with uncommitted Phase 1 docs `AGENTS.md`, `docs/BUILD_PLAN.md`, `docs/IMPLEMENTATION_LOG.md`)
- **Files changed**:
  - `main.py` (modified) — added `_normalize_header`, `classify_csv_column`, `redact_structured_cell`, and wired per-file column classification into `process_csv`.
  - `tests/test_csv_redaction.py` (created) — standard-library `unittest` regression suite for CSV/TSV column classification, clinician preservation, blanks/markers, quoted commas, and Hindi headers.
  - `docs/BUILD_PLAN.md` (modified) — marked Phase 2 verified; clarified Phase 4 (internal grouping) vs. Phase 5 (exported linkage via `check_dev.py`).
  - `docs/IMPLEMENTATION_LOG.md` (modified) — added Phase 2 entry.

### Classification Rules & Ambiguities
- **Normalization**: Only a matching copy of each header is lowercased (`casefold`), `'s`/`’s` normalized, and split on separators; original exported headers are preserved verbatim.
- **Patient Name (`[PATIENT_NAME]`)**: Explicit phrases (`patient name`, `patients name`, `pt name`, `beneficiary name`, `subject name`, `rogi ka naam`, `रोगी का नाम`, etc.) or `name`/`naam`/`नाम` paired with a patient-context token, excluding non-patient tokens (`doctor`, `dr`, `ref_doctor` via `doctor`, `father`, `mother`, `hospital`, `drug`, `test`, `sample`, `bill`, `claim`, `pmjay`, etc.).
- **Hospital ID (`[MRN]`)**: Explicit tokens (`mrn`, `uhid`, `crn`, `एमआरएन`, `यूएचआईडी`) or multi-token phrases (`medical record number/no/id`, `hospital id/no/number`, `patient id/no/number`, `registration no/number`, `अस्पताल आईडी`, etc.), excluding non-patient IDs (`sample_id`, `bill_no`, `pmjay_id`, `policy_no`, `package_code`).
- **Ambiguities**: Bare `Name` and `ID` have no patient/hospital context and are intentionally left unredacted. Blanks and existing markers (`[PATIENT_NAME]`, `[MRN]`, `[NAME]`) are preserved without incrementing `Stats.identifiers`.

### Commands Run (Windows PowerShell, `secret-wards/`)
```powershell
py -3 -m unittest discover -s tests -v
$env:RAKSHA_SECRET="practice"
py -3 main.py --input ..\Secret-Wards-ToolKit-main\dev\input --output out\phase2_csv
py -3 ..\Secret-Wards-ToolKit-main\validate_output.py --input ..\Secret-Wards-ToolKit-main\dev\input --output out\phase2_csv
py -3 ..\Secret-Wards-ToolKit-main\check_dev.py --output out\phase2_csv --show 0
```

### Measured Before / After (`dev/input`, dataset-wide checker counts)
| Metric | Phase 1 Baseline | Phase 2 |
|---|---|---|
| Unit tests (`tests/`) | N/A | 2 / 2 passed |
| Contract validator | `CONTRACT OK` | `CONTRACT OK` |
| Total PII leaked | 2,718 / 3,230 (84.1%) | 1,986 / 3,230 (61.5%) |
| `PATIENT_NAME` leaked | 911 / 962 (94.7%) | 560 / 962 (58.2%) |
| `MRN` leaked | 817 / 850 (96.1%) | 436 / 850 (51.3%) |
| Canaries found | 4 / 4 | 4 / 4 |
| Medical values kept | 4,855 / 4,855 (100.0%) | 4,855 / 4,855 (100.0%) |
| Raw copies flagged | 0 | 0 |

### Next Task
- **Phase 3**: Contextual text and JSON detection (Latin/Devanagari/Hinglish names, honorifics, relatives, addresses, DOB, meaning traps) plus non-content leak channels (filenames, CSV headers, JSON keys, metadata, base64) and canary elimination.

---

## Phase 3A: Contextual Text & Ordinary JSON Record Content — Verified

- **Starting commit**: `4df7460` (with uncommitted Phase 1/2 work)
- **Files changed**:
  - `main.py` (modified) — replaced broad `(?<=name:)` regex with span-based `find_text_pii()` + `clean_text()`, added `classify_json_field()` and patient-context-aware `clean_value()` for ordinary JSON while keeping FHIR Bundles on their existing path, and allowed unambiguous `MRN`/`UHID` tokens even when prefixed (e.g., `hospital_uhid`).
  - `tests/test_text_json_redaction.py` (created) — `unittest` suite covering Hindi/English patient labels, same-name clinician preservation, `S/O` + `C/O` + `Attendant` relative handling, vitals/doses on the same line, and nested ordinary JSON with numeric clinical values.
  - `docs/BUILD_PLAN.md` (modified) — split Phase 3 into 3A (Verified) and 3B.
  - `docs/IMPLEMENTATION_LOG.md` (modified) — added Phase 3A entry.

### Detection Rules & Meaning-Trap Fix
- **TXT (`find_text_pii` → `clean_text`)**: Extracts non-overlapping `(start, end, kind)` spans before replacement for labeled `PATIENT_NAME` (English/Hindi/Hinglish), `RELATIVE_NAME` (explicit labels + `S/O`, `D/O`, `W/O`, `son/daughter/wife/husband of`), `MRN` (`UHID`, `MRN`, `CRN`, `Registration No`, `पंजीकरण सं.`, etc.), and `PHONE`/`AADHAAR`/`EMAIL`/`PAN`.
- **Meaning-trap fix**: Initial run matched `H/O` as a relative prefix and dropped 57 clinical values (`4798/4855`). Removed `H/O`, `F/O`, `M/O` (clinical shorthand such as "History Of") so clinical preservation returned to `4855/4855`.
- **Ordinary JSON (`clean_value`)**: Tracks `in_patient_ctx` (`patient`, `patients`, `beneficiary`, `rogi`, `mareez`) so nested `"name"` redacts to `[PATIENT_NAME]` while `"referred_by"` and numeric clinical values (`age`, `value`) remain untouched.

### Commands Run (Windows PowerShell, `secret-wards/`)
```powershell
py -3 -m unittest discover -s tests -v
$env:RAKSHA_SECRET="practice"
py -3 main.py --input ..\Secret-Wards-ToolKit-main\dev\input --output out\phase3a
py -3 ..\Secret-Wards-ToolKit-main\validate_output.py --input ..\Secret-Wards-ToolKit-main\dev\input --output out\phase3a
py -3 ..\Secret-Wards-ToolKit-main\check_dev.py --output out\phase3a --show 0
```

### Measured Before / After (`dev/input`, dataset-wide checker counts)
| Metric | Phase 2 | Phase 3A |
|---|---|---|
| Unit tests (`tests/`) | 2 / 2 passed | 5 / 5 passed |
| Contract validator | `CONTRACT OK` | `CONTRACT OK` |
| Total PII leaked | 1,986 / 3,230 (61.5%) | 1,482 / 3,230 (45.9%) |
| `PATIENT_NAME` leaked | 560 / 962 (58.2%) | 351 / 962 (36.5%) |
| `MRN` leaked | 436 / 850 (51.3%) | 259 / 850 (30.5%) |
| `RELATIVE_NAME` leaked | 232 / 232 (100.0%)* | 114 / 232 (49.1%) |
| Canaries found | 4 / 4 | 4 / 4 |
| Medical values kept | 4,855 / 4,855 (100.0%) | 4,855 / 4,855 (100.0%) |
| Raw copies flagged | 0 | 0 |

*\*`RELATIVE_NAME` was `232/232` in both Phase 1 and Phase 2.*

### Remaining Gaps & Next Task
- **Next task (Phase 3B)**: Handle non-content leak channels (`filename 100%`, `base64 100%`, `metadata 100%`, `key 100%`, `header 100%`), eliminate `4/4` canaries, and address remaining Hinglish/address/DOB/unlabeled-mention leaks.

---

## Phase 3B: Non-Content Leak Channels — Verified (Partial Canary Target)

- **Starting commit**: `4df7460` (with uncommitted Phase 1–3A work)
- **Files changed**:
  - `main.py` (modified) — added `sanitize_rel_path()`, `_unique_key()`, `_sanitize_header_cell()`, `_sanitize_embedded_b64()`, metadata path/user redaction, and container-key (`by_name`, `by_uhid`, etc.) sanitization; wired `out_rel` across `sanitized/`, `report.json`, and `records.jsonl`.
  - `tests/test_channels_3b.py` (created) — `unittest` suite covering path-rename collisions, CLI end-to-end consistency across `sanitized/` + `report.json` + `records.jsonl`, JSON key collisions, and valid/malformed Base64 attachments.
  - `docs/BUILD_PLAN.md` (modified) — updated Phase 3B status.
  - `docs/IMPLEMENTATION_LOG.md` (modified) — added Phase 3B entry.

### Path, Locator, and Channel Decisions
- **Paths**: `sanitize_rel_path(rel, used_paths)` hashes PII-bearing directory or filename stem components (`doc_<sha256[:10]><ext>`) and disambiguates collisions with `_2`, `_3`, ... while preserving normal paths and extensions. `out_rel` is resolved once before `process_*` so `sanitized/`, `report.json`, and `records.jsonl` match identically and original filenames never appear in outputs or error reasons.
- **CSV headers & JSON keys**: `_sanitize_header_cell` and `_unique_key` disambiguate collisions (`_2`, `_3`) instead of overwriting. Container dicts (`by_name`, `by_uhid`, `by_phone`, `by_mrn`) sanitize child keys to typed placeholders.
- **JSON locators**: When a top-level list key in ordinary JSON is identifying, `process_json` falls back to `"doc"` in `records.jsonl` (per `SPEC.md` §6, `"doc"` covers the whole file) rather than emitting raw identifiers in `loc`.
- **Metadata & embedded payloads**: `_export_meta` / `meta` / `metadata` / `export_meta` sanitize `source_path`-style keys and user/author keys. `attachment.data` is Base64-decoded only for bounded (`<= 262,144` chars, depth `< 4`) `text/*` or `application/json` payloads; malformed or unsupported payloads become `[MALFORMED_ATTACHMENT]` / `[UNSUPPORTED_ATTACHMENT]` (no raw passthrough).

### Commands Run (Windows PowerShell, `secret-wards/`)
```powershell
py -3 -m unittest discover -s tests -v
$env:RAKSHA_SECRET="practice"
py -3 main.py --input ..\Secret-Wards-ToolKit-main\dev\input --output out\phase3b
py -3 ..\Secret-Wards-ToolKit-main\validate_output.py --input ..\Secret-Wards-ToolKit-main\dev\input --output out\phase3b
py -3 ..\Secret-Wards-ToolKit-main\check_dev.py --output out\phase3b --show 0
```

### Measured Before / After (`dev/input`, dataset-wide checker counts)
| Metric | Phase 3A | Phase 3B |
|---|---|---|
| Unit tests (`tests/`) | 5 / 5 passed | 8 / 8 passed |
| Contract validator | `CONTRACT OK` | `CONTRACT OK` |
| Files exported / quarantined | 195 / 5 | 195 / 5 |
| Total PII leaked | 1,482 / 3,230 (45.9%) | 1,405 / 3,230 (43.5%) |
| `header` channel leaked | 100.0% | 0.0% |
| `filename` channel leaked | 100.0% | 20.8% |
| `metadata` channel leaked | 100.0% | 42.5% |
| `key` channel leaked | 100.0% | 50.0% |
| `base64` channel leaked | 100.0% | 90.0% |
| Canaries found | 4 / 4 | 4 / 4 |
| Medical values kept | 4,855 / 4,855 (100.0%) | 4,855 / 4,855 (100.0%) |
| Raw copies flagged | 0 | 0 |

### Known Gaps & Next Task
- **Partial canary/channel result**: `4/4` canaries and remaining `base64` (`90%`) / `metadata` (`42.5%`) / `filename` (`20.8%`) / `key` (`50%`) leaks stem from unlabeled prose, address/DOB fields (Phase 5), and FHIR Bundles (deferred to Phase 6).
- **Next task (Phase 4)**: Cross-file internal patient linkage with indexed candidates and conflict checks, extracting evidence from original records before redaction.

---

## Phase 4: Internal Cross-File Patient Linkage — Verified

- **Starting commit**: `4df7460` (with uncommitted Phase 1–3B work)
- **Files changed**:
  - `main.py` (modified) — added `RecordEvidence`, normalization/issuer-scoping helpers, `extract_csv_evidences()`, `extract_json_evidences()`, `extract_txt_evidence()`, `resolve_patient_groups()`, and two-pass `run_pipeline()` feeding `main()`.
  - `tests/test_linkage_4.py` (created) — 6 `unittest` cases covering cross-script matching, scoped vs. unknown-issuer MRNs, homonyms/shared phones, ambiguous fragments, weak bridges across conflicting groups, input-order determinism, and multi-format CLI integration.
  - `docs/BUILD_PLAN.md` (modified) — marked Phase 4 verified.
  - `docs/IMPLEMENTATION_LOG.md` (modified) — added Phase 4 entry.

### Key Decisions & Limitations
- **Two-pass extraction before redaction**: `run_pipeline()` parses eligible `.csv`/`.tsv`/`.json`/`.txt` files in Pass 1 (`RecordEvidence` keyed by `(source_rel, orig_loc)`), resolves internal clusters in Pass 2 (`resolve_patient_groups()`), and executes Phase 3B redaction/export in Pass 3.
- **Conservative indexed resolution**: Buckets on `aadhaar`, `abha`, `(issuer, mrn)`, `phone`, and `email` (capping `phone`/`email` buckets at `20` records). Tier 2 (`phone`/`email`) requires corroborating `dob` or `name`+`sex`/`relative`. Hard conflicts (`aadhaar`, `abha`, `sex`, `dob`, same-issuer `mrn`, same-script disjoint names) block both pairwise edges and group-level merges (preventing weak bridges).
- **Issuer scoping**: Hospital IDs are scoped to reliably known issuers (`arogya`, `dhhardoi`, `jeevanjyoti`, `jjh`, `sanjeevani`, or explicit JSON `facility`/`hospital`); missing/unknown issuers never count as shared.
- **Limitations**: Bare-name-only records, uncorroborated phones, and FHIR Bundles (deferred to Phase 6) abstain (`None`).

### Commands Run (Windows PowerShell, `secret-wards/`)
```powershell
py -3 -m unittest discover -s tests -v
$env:RAKSHA_SECRET="practice"
py -3 main.py --input ..\Secret-Wards-ToolKit-main\dev\input --output out\phase4
py -3 ..\Secret-Wards-ToolKit-main\validate_output.py --input ..\Secret-Wards-ToolKit-main\dev\input --output out\phase4
py -3 ..\Secret-Wards-ToolKit-main\check_dev.py --output out\phase4 --show 0
```

### Measured Results
- **Synthetic tests (`tests/`)**: `14 / 14` passed (`6 / 6` new Phase 4 linkage tests: cross-script match linked, 0 false merges, homonyms/shared-phone/fragments abstained, weak bridge blocked, order-invariant, CLI integration verified).
- **Practice dataset (`out/phase4`)**: `CONTRACT OK`, `195` sanitized / `5` quarantined, `1,405 / 3,230` (`43.5%`) leaked, `4,855 / 4,855` (`100.0%`) medical values kept, `0` raw copies, `4/4` canaries (unchanged from 3B; remaining in unlabeled prose, address/DOB fields, and FHIR Bundles for Phases 5–6).
- **Byte-for-byte check vs. `out/phase3b`**: `BYTE_IDENTICAL_3B_VS_4: True` across all `196` files (`sanitized/` + `records.jsonl`).

### Phase 5 Integration Point & Open Items
- **Internal mapping for Phase 5**: `run_pipeline()` produces `internal_groups: dict[tuple[str, str], str | None]` mapping `(source_rel, orig_loc)` → `"GRP-XXXX"` (or `None` when abstaining). In Pass 3, each `(rel, orig_loc)` pairs with `out_rel` (`f"sanitized/{out_rel}"`) and `orig_loc` (`row:N`, `/{pointer_key}/{i}`, or `doc`) to inject `pseudonym(group_id)` into both `records.jsonl` (`patient`) and the exported record safely.
- **Open item**: `4/4` practice canaries (unlabeled prose, address/DOB, FHIR) remain open for Phases 5–6.

---

## Phase 5: Keyed Pseudonyms & Quasi-Identifier Transformations — Verified

- **Starting commit**: `4df7460` (with uncommitted Phase 1–4 work)
- **Files changed**:
  - `main.py` (modified) — added `assign_group_pseudonyms()` (collision-free HMAC `PSN-...`), dynamic `secret` support in `pseudonym()` / `date_shift_days()` / `shift_date()`, record-level PSN injection in `process_csv()` / `process_json()` / `process_text()`, `_classify_qi_col()`, `_shift_date_str()`, `_band_age_str()`, `_band_age_sex_str()`, DOB/address/PIN/village redaction, and `Stats` reset in `run_pipeline()`.
  - `tests/test_linkage_4.py` (modified) — updated CLI integration assertion to verify Phase 5 exported PSNs and homonym abstention.
  - `tests/test_pseudonym_export_5a.py` (created) — Checkpoint A tests for cross-format PSN injection (CSV, renamed TXT, JSON with PII key), abstentions, conflicting identities, and distinct-group PSN uniqueness.
  - `tests/test_privacy_5b.py` (created) — Checkpoint B tests for same-secret determinism, different-secret unlinkability with preserved 9-day stay, DOB/PIN/address redaction, `age_band`, and `report.json` counter accuracy.
  - `docs/BUILD_PLAN.md` (modified) — marked Phase 5 verified.
  - `docs/IMPLEMENTATION_LOG.md` (modified) — added Phase 5 entry.

### Key Decisions & Unsupported Shapes
- **Checkpoint A (Pseudonyms)**: `assign_group_pseudonyms()` maps each `GRP-XXXX` to a unique `PSN-...` keyed by `RAKSHA_SECRET` (retrying on 30-bit collision). PSNs are written into the record's `MRN` (preferred) or `PATIENT_NAME` field in CSV/TSV/JSON/TXT (or `Patient: PSN-...` header in TXT) and matched in `records.jsonl`.
- **Unsupported / Deferred Shapes**: JSON list-of-dicts items whose identity lives only in a top-level `patient` object (e.g., `/results/i` in lab reports) have no in-record identity field, so they keep `patient: null` to avoid unbacked consistency claims. FHIR Bundles remain deferred to Phase 6.
- **Checkpoint B (Privacy)**: Linked records shift recognized clinical/event dates (`admission_date`, `discharge_date`, `reg_date`, `collected_on`, `reported_on`, etc.) using one secret-dependent offset per `GRP-XXXX`, preserving stay lengths and between-visit intervals. `DOB` and fine-grained address fields (`address`, `village`, `locality`, `landmark`, `house`, `pin`) are redacted; `district` is preserved; `age` / `age_sex` in CSV/TSV and string JSON fields use 5-year `age_band()` (JSON integer types kept intact); `records_suppressed` stays `0` via safe widening.

### Commands Run (Windows PowerShell, `secret-wards/`)
```powershell
py -3 -m unittest discover -s tests -v
$env:RAKSHA_SECRET="practice"
py -3 main.py --input ..\Secret-Wards-ToolKit-main\dev\input --output out\phase5
py -3 ..\Secret-Wards-ToolKit-main\validate_output.py --input ..\Secret-Wards-ToolKit-main\dev\input --output out\phase5
py -3 ..\Secret-Wards-ToolKit-main\check_dev.py --output out\phase5 --show 0
```

### Measured Results (`out/phase5`)
- **Unit tests (`tests/`)**: `18 / 18` passed (`0.564s`).
- **Contract validator**: `CONTRACT OK` (`195` sanitized, `5` quarantined, `823` records).
- **PII leaked**: `840 / 3,230` (`26.0%`, down from `1,405 / 3,230` / `43.5%` in Phase 4); `VILLAGE` `41/150`, `LOCALITY` `25/103`, `HOUSE` `20/136`, `PIN` `19/136`, `DOB` `19/111`, `LANDMARK` `14/64`.
- **Clinical values kept**: `4,855 / 4,855` (`100.0%`).
- **Patient linking**: `precision 1.00`, `recall 0.15`, `F0.5 0.48` (`wrong merges: 0`).
- **Canaries**: `4 / 4` remaining (in FHIR Bundles, unlabeled base64 prose, and remaining metadata/filename channels); **Raw copies**: `0`.

### Phase 6 Handoff
- **Next task (Phase 6)**: Harden FHIR R4 Bundle sanitization and reference resolution (`urn:uuid:` / `Resource/id`), plus deep-JSON/quarantine/determinism edge cases and remaining canary channels.

---

## Phase 6: FHIR R4 Sanitization, Quarantine Hardening & Determinism — Verified

- **Starting commit**: `4df7460` (with uncommitted Phase 1–5 work)
- **Files changed**:
  - `main.py` (modified) — added `extract_fhir_evidences()`, `_validate_fhir_bundle()`, `sanitize_fhir_bundle()`, `_sanitize_fhir_patient()`, `_rewrite_fhir_refs()`, `_shift_fhir_dates()`, `_sanitize_fhir_div()`; hardened `run_pipeline()` for null bytes (`null_bytes`), `RecursionError` (`deep_json`), and `report.json`/`records.jsonl` reconciliation; fixed `PYTHONHASHSEED` non-determinism in `_pair_conflicts()` when a record has multiple MRNs for the same issuer.
  - `tests/test_fhir_6.py` (created) — `unittest` cases for FHIR R4 sanitization (`urn:uuid:`, `Resource/id`, `#contained`, `http://`), `Practitioner`/`Organization`/clinical value preservation, single-patient CLI linkage, multi-patient abstention, and unresolved-reference quarantine.
  - `docs/BUILD_PLAN.md` (modified) — marked Phase 6 verified with validation scope note.
  - `docs/IMPLEMENTATION_LOG.md` (modified) — added Phase 6 entry.

### FHIR Support, Unsupported Cases & Determinism Fix
- **Supported reference forms**: `urn:uuid:<uuid>` (via `entry[].fullUrl`), relative `Resource/id` (via `resourceType`/`id`), `#contained` (via `resource.contained[].id`), and external `http(s)://` links (preserved untouched, never fetched).
- **Unsupported / abstained / quarantined cases**: Multi-patient or 0-patient Bundles abstain (`patient: null`) while still sanitizing `Patient` resources; Bundles missing `entry`/`type`/`resourceType` or with unresolved internal references quarantine as `invalid_fhir_bundle` with no output file.
- **Determinism fix**: Two-run comparison initially showed 13 files differing due to `PYTHONHASHSEED` affecting `{iss: mrn for iss, mrn in a.scoped_mrns}` when a FHIR `Patient` held 2 MRNs for the same issuer. Fixed `_pair_conflicts()` to compare issuer MRN sets (`not (a_by_iss[iss] & b_mrns)`) and sorted `ev.scoped_mrns` during bucketing.
- **Validation scope**: `validate_output.py` checks the submission contract (`CONTRACT OK`), and `_validate_fhir_bundle` + `tests/test_fhir_6.py` verify Bundle structure and internal reference resolution; neither runs an external FHIR R4 schema validator.

### Commands Run (Windows PowerShell, `secret-wards/`)
```powershell
py -3 -m unittest discover -s tests -v
$env:RAKSHA_SECRET="practice"
py -3 main.py --input ..\Secret-Wards-ToolKit-main\dev\input --output out\phase6_a
py -3 main.py --input ..\Secret-Wards-ToolKit-main\dev\input --output out\phase6_b
py -3 ..\Secret-Wards-ToolKit-main\validate_output.py --input ..\Secret-Wards-ToolKit-main\dev\input --output out\phase6_a
py -3 ..\Secret-Wards-ToolKit-main\check_dev.py --output out\phase6_a --show 0
```

### Measured Before / After (`dev/input`, dataset-wide checker counts)
| Metric | Phase 5 | Phase 6 |
|---|---|---|
| Unit tests (`tests/`) | 18 / 18 passed | 20 / 20 passed |
| Determinism (`sanitized/` + `records.jsonl`) | Not re-run | Byte-identical (`196` files) |
| Contract validator | `CONTRACT OK` | `CONTRACT OK` |
| Files exported / quarantined | 195 / 5 | 195 / 5 |
| Total PII leaked | 840 / 3,230 (26.0%) | 719 / 3,230 (22.3%) |
| Clinical values kept | 4,855 / 4,855 (100.0%) | 4,855 / 4,855 (100.0%) |
| Linkage P / R / F0.5 (wrong merges) | 1.00 / 0.15 / 0.48 (0) | 1.00 / 0.17 / 0.51 (0) |
| Canaries found / Raw copies | 4 / 4 · 0 | 4 / 4 · 0 |

### Carried to Phase 7
- Ordinary JSON parent-owned results (`/results/i` in lab reports lacking in-item identity fields).
- Residual `4/4` canaries and non-FHIR leaks (`hinglish 100%`, `AADHAAR_MASKED 100%`, `INSURANCE_ID 68.2%`, `base64 90%`, `key 50%`, `metadata 42.5%`, `filename 20.8%`, unlabeled `PATIENT_NAME`/`MRN`/`RELATIVE_NAME`/`VILLAGE`).

---

## Phase 7: Held-Out Evaluation & Targeted Fixes — Verified (Partial Privacy Target)

- **Starting commit**: `4df7460` (with uncommitted Phase 1–6 work)
- **Files changed**:
  - `main.py` (modified) — two bounded fixes: (1) added `AADHAAR_MASKED` regex, Hinglish relative labels (`Pita/Mata/Pati/Patni Ka Naam`), and `INSURANCE_ID` column/text detection (`pmjay_id`, `policy_no`, `insurance_id`, `payer_pan` checked before `_NON_PATIENT_COL_TOKENS`); (2) stripped leading `\ufeff` in `decode()` so UTF-16/BOM notes match line-start labels.
  - `tests/test_acceptance_7.py` (created) — synthetic acceptance suite (baseline `1/3` passing before fixes -> `4/4` passing after fixes, including fresh `policy_no`/`****-****-5566`/`Pati Ka Naam` variation and 500-row CSV stress test).
  - `docs/BUILD_PLAN.md` (modified) — marked Phase 7 verified (partial privacy target).
  - `docs/IMPLEMENTATION_LOG.md` (modified) — added Phase 7 entry.

### Fixes Selected & Parent-Owned JSON Assessment
- **Fix 1 (Direct-ID & Hinglish/Masked-Aadhaar/Insurance-ID gaps)**: Eliminated `AADHAAR_MASKED` (`16/16` → `0/16`) and `INSURANCE_ID` (`15/22` → `0/22`) leaks and added Hinglish relative labels (`Pita/Mata/Pati/Patni Ka Naam`).
- **Fix 2 (`decode()` BOM/ZWNBSP normalization)**: Fixed UTF-16/BOM leading `\ufeff` blocking `^`-anchored label detection on line 1.
- **Parent-owned JSON (`/results/i`)**: Assessed in `test_parent_owned_json_result_and_multi_patient_abstention`. Because `results[i]` has no in-item identity field and `SPEC.md` §4/§6 require preserving JSON structure while ensuring any claimed `PSN` appears inside the record, `/results/i` remains `patient: null` (gap documented).

### Commands Run (Windows PowerShell, `secret-wards/`)
```powershell
py -3 -m unittest discover -s tests -v
$env:RAKSHA_SECRET="practice"
py -3 main.py --input ..\Secret-Wards-ToolKit-main\dev\input --output out\phase7
py -3 ..\Secret-Wards-ToolKit-main\validate_output.py --input ..\Secret-Wards-ToolKit-main\dev\input --output out\phase7
py -3 ..\Secret-Wards-ToolKit-main\check_dev.py --output out\phase7 --show 0
```

### Measured Before / After (`dev/input` & Synthetic Suite)
| Metric | Phase 6 Baseline | Phase 7 Final |
|---|---|---|
| Acceptance suite (`test_acceptance_7.py`) | 1 / 3 passed (2 failed) | 4 / 4 passed (incl. fresh + 500-row stress) |
| Full unit suite (`tests/`) | 20 / 20 passed | 24 / 24 passed (`0.676s`) |
| Contract validator | `CONTRACT OK` | `CONTRACT OK` |
| Files exported / quarantined | 195 / 5 | 195 / 5 |
| Total PII leaked | 719 / 3,230 (22.3%) | 688 / 3,230 (21.3%) |
| `AADHAAR_MASKED` / `INSURANCE_ID` leaked | 16/16 · 15/22 | 0/16 · 0/22 |
| Clinical values kept | 4,855 / 4,855 (100.0%) | 4,855 / 4,855 (100.0%) |
| Linkage P / R / F0.5 (wrong merges) | 1.00 / 0.17 / 0.51 (0) | 1.00 / 0.17 / 0.51 (0) |
| Canaries found / Raw copies | 4 / 4 · 0 | 4 / 4 · 0 |
| Timing / Peak RSS (Windows) | — | `1.39s` / `0.0 MB` (`resource` unavailable on Windows) |

### Remaining Risks for Phase 8 Submission
- `4/4` practice canaries and `688/3,230` leaks remain in unlabeled prose, `hinglish` (`100%`), `base64` (`90%`), `key` (`50%`), `metadata` (`42.5%`), `filename` (`20.8%`), and unlabeled `PATIENT_NAME`/`MRN`/`RELATIVE_NAME`/`VILLAGE`.
- Phase 8 must verify `raksha.toml` team name/command, Linux `python3` / `check_submission.py` compatibility, and prepare the two-page brief and demo.

---

## Phase 8: Submission Validation, Brief & Demo — Verified

- **Starting commit**: `4df7460` (with uncommitted Phase 1–7 work)
- **Files changed**:
  - `raksha.toml` (modified) — set `name = "secret-wards"` and portable `run = "python3 main.py --input {input} --output {output}"`.
  - `README.md` (modified) — 460-word guide covering setup/run (Linux & Windows PowerShell), `RAKSHA_SECRET`, the 3 output artifacts, architecture overview, demo link, and known limits.
  - `main.py` (modified) — required at least one digit in `_PATH_ID_TOKEN_RX` after demo verification showed `ADM` falsely matching `admission_date` in CSV headers.
  - `docs/brief.html` & `docs/brief.pdf` (created) — 2-page A4 project brief (`102,770` bytes, `2` pages verified, team = Code Comets / Mohammed Shaikh & Hanzala, repo URL clickable) rendered via headless Edge from the toolkit template.
  - `demo/README.md` & `demo/input/*` (created) — fictional 3-file demo (`sanjeevani_reg.csv`, `sanjeevani_note.txt`, `ambiguous_note.txt`) showing cross-file linkage (`PSN-EYMNZT`, 9-day stay preserved, `HbA1c 6.8%`) and ambiguous abstention (`patient: null`).
  - `docs/BUILD_PLAN.md` & `docs/IMPLEMENTATION_LOG.md` (modified) — Phase 8 completion record.

### Candidate Tested & Verification Results
- **Candidate**: Clean temporary copy (`/tmp/sw-candidate-9icFiM` in WSL) containing `main.py`, `raksha.toml`, `requirements.txt`, `README.md`, `AGENTS.md`, `.gitignore`, `config/`, `docs/`, `tests/`, `demo/` (no `out/`, no toolkit, no practice truth).
- **Unit tests (`py -3 -m unittest discover -s tests -v`)**: `24 / 24` passed (`0.697s`).
- **Practice run (`out/phase8`, `RAKSHA_SECRET=practice`)**: `CONTRACT OK`, `195` sanitized / `5` quarantined, `688 / 3,230` (`21.3%`) leaked, `4,855 / 4,855` (`100.0%`) clinical values kept, `P=1.00 / R=0.17 / F0.5=0.51` (`0` wrong merges), `4/4` canaries, `0` raw copies.
- **WSL Linux `check_submission.py --repo /tmp/sw-candidate-9icFiM --run`**: Exit code `0`, `READY TO SUBMIT` (`0` failures, `0` warnings; `3.8s` runtime; same-secret deterministic, different-secret keyed, no secret leaked, input unchanged).
- **Demo run (`out/demo_run`, `RAKSHA_SECRET=demo-secret`)**: `sanjeevani_reg.csv` and `sanjeevani_note.txt` linked as `PSN-EYMNZT` with `admission_date`/`discharge_date` shifted 9 days apart (`2026-07-26` → `2026-08-04`); `ambiguous_note.txt` stayed `patient: null`.

### Pending Before External Submission
- Commit and push changes to `https://github.com/hanzala-sst/secret-wards` so the public GitHub repo matches the verified local candidate.
- Optionally run one explicit network-disabled check on Linux/WSL before submitting.
