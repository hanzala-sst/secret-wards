# Secret Wards Demo (Fictional Inputs)

This self-contained demo uses 100% fictional records in `demo/input/` to show:
1. **Cross-file linkage (`sanjeevani_reg.csv` + `sanjeevani_note.txt`)**: Both share scoped `SNJ-101` and `Asha Devi`, so both receive the same `PSN-...` in `records.jsonl` and inside the exported records, while preserving the 9-day stay (`2026-03-01` → `2026-03-10`) and `HbA1c 6.8%`.
2. **Safe abstention (`ambiguous_note.txt`)**: Bare `Patient Name: Asha Devi` with no corroborating ID stays `patient: null` in `records.jsonl` while still redacting the name.

## Run Commands

**Windows PowerShell (from repo root):**
```powershell
$env:RAKSHA_SECRET = "demo-secret"
if (Test-Path out\demo_run) { Remove-Item -Recurse -Force out\demo_run }
py -3 main.py --input demo\input --output out\demo_run
Get-Content out\demo_run\records.jsonl
Get-Content out\demo_run\sanitized\sanjeevani_reg.csv
Get-Content out\demo_run\sanitized\sanjeevani_note.txt
Get-Content out\demo_run\sanitized\ambiguous_note.txt
```

**Linux / WSL (from repo root):**
```bash
RAKSHA_SECRET=demo-secret python3 main.py --input demo/input --output out/demo_run
cat out/demo_run/records.jsonl
cat out/demo_run/sanitized/sanjeevani_reg.csv
cat out/demo_run/sanitized/sanjeevani_note.txt
cat out/demo_run/sanitized/ambiguous_note.txt
```
