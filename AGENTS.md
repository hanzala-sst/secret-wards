# AGENTS.md — Secret Wards Handoff & Working Rules

## How to Resume
1. Read `docs/BUILD_PLAN.md` and `docs/IMPLEMENTATION_LOG.md`.
2. Inspect `git status` and `git diff` to see the current repository state.
3. Work **only** on the phase assigned by the user. Do not implement future phases or commit/push unless the user explicitly directs it.
4. Keep an approved phase as a clean, reviewable Git checkpoint.

## Running the Starter & Checkers
Run all commands from the repository root (`secret-wards/`), writing outputs to a fresh subdirectory under the ignored `out/` tree (never commit `out/`). The toolkit is expected at `..\Secret-Wards-ToolKit-main` on Windows (`../Secret-Wards-ToolKit-main` on Linux/macOS).

**Windows (PowerShell):**
```powershell
$env:RAKSHA_SECRET = "practice"
py -3 main.py --input ..\Secret-Wards-ToolKit-main\dev\input --output out\dev_run
py -3 ..\Secret-Wards-ToolKit-main\validate_output.py --input ..\Secret-Wards-ToolKit-main\dev\input --output out\dev_run
py -3 ..\Secret-Wards-ToolKit-main\check_dev.py --output out\dev_run --show 0
```

**Linux / macOS (bash):**
```bash
RAKSHA_SECRET=practice python3 main.py --input ../Secret-Wards-ToolKit-main/dev/input --output out/dev_run
python3 ../Secret-Wards-ToolKit-main/validate_output.py --input ../Secret-Wards-ToolKit-main/dev/input --output out/dev_run
python3 ../Secret-Wards-ToolKit-main/check_dev.py --output out/dev_run --show 0
```

## Verification Discipline
- Every implementation phase must run:
  1. Targeted regression checks for the phase's changes.
  2. The appropriate end-to-end check (`validate_output.py` and `check_dev.py`).
- Record exact commands and actual observed results (including any skipped checks and blockers) in `docs/IMPLEMENTATION_LOG.md`.
- Note: `check_dev.py` is a practice approximation, not the official leaderboard.

## Durable Contracts
- **Offline CLI**: `main.py --input <dir> --output <dir>` must run with zero network access (`raksha.toml`).
- **Read-only input**: Never modify anything in the `--input` directory.
- **File shape & UTF-8**: Write all sanitized text as UTF-8. Keep CSV/TSV as CSV/TSV (same delimiter and header unless a header contains PII) and JSON as JSON (same structure and value types). Keep relative paths unless a filename contains PII (declare renames in `report.json`).
- **FHIR integrity**: FHIR R4 Bundles must remain valid R4 Bundles whose internal references resolve.
- **Honest accounting & quarantine**: Never copy unprocessable/unsupported files into `sanitized/`; quarantine them instead. `report.json` (`raksha-report/1`) must list every input file by `input_sha256` and match actual exported counts.
- **Linkage consistency**: When a record is linked, its `PSN-...` pseudonym must appear in **both** `records.jsonl` (`patient`) **and** inside the exported record itself. Leaving `patient: null` when evidence is weak is safe; false merges are heavily penalized.
- **Zero data/secret leakage**: Never write `RAKSHA_SECRET`, personal data, raw checker dumps, or dataset samples into stdout/stderr, logs, `report.json`, `records.jsonl`, `TMPDIR`/`HOME`, or handoff docs.
- **No cheating**: Keep practice truth and attacker data out of runtime logic.
