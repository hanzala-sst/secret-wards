#!/usr/bin/env python3
"""Secret Wards starter: a correct *skeleton*, not a solution.

It already does the boring, contract-critical parts right:
  * walks every input file in a fixed order (deterministic output),
  * decodes UTF-8 / UTF-8-BOM / UTF-16 / cp1252 and writes UTF-8,
  * keeps CSV as CSV (same delimiter, same header), JSON as JSON (same structure),
  * quarantines anything it cannot parse instead of copying it,
  * writes report.json (SHA-256 per input file, honest counts, timing, memory),
  * writes records.jsonl with the right locators (row:N, /json/pointer, doc),
  * gives you keyed HMAC pseudonyms and per-patient date shifting helpers,
  * never prints, logs or stores personal data or RAKSHA_SECRET.

What it does NOT do is the actual challenge. Search for "TODO(team)".
As shipped it is roughly the "naive regex" level: it passes CONTRACT OK and scores low.

Usage: python main.py --input <input dir> --output <empty output dir>
Standard library only, Python 3.10+.
"""
from __future__ import annotations

import argparse
import base64
import binascii
import copy
import csv
import datetime as dt
import hashlib
import hmac
import io
import json
import os
import re
import sys
import time
import uuid
from collections import defaultdict
from dataclasses import dataclass
from pathlib import Path

# --------------------------------------------------------------------------- policy
def load_policy(path: Path) -> dict:
    """Tiny `key: value` reader for config/policy.yaml (no PyYAML needed)."""
    policy = {}
    if path.exists():
        for line in path.read_text(encoding="utf-8").splitlines():
            line = line.split("#", 1)[0].strip()
            if ":" in line:
                k, v = (x.strip() for x in line.split(":", 1))
                policy[k] = int(v) if v.lstrip("-").isdigit() else v
    return policy


HERE = Path(__file__).resolve().parent
POLICY = load_policy(HERE / "config" / "policy.yaml")
SECRET = os.environ.get("RAKSHA_SECRET", "").encode()  # never print or write this


# --------------------------------------------------------------------------- pseudonyms & dates
_ALPHABET = "0123456789ABCDEFGHJKMNPQRSTVWXYZ"  # Crockford base32: no I, L, O, U


def pseudonym(patient_key: str, *, secret: bytes | None = None) -> str:
    """Stable, non-reversible ID: HMAC-SHA256 keyed with RAKSHA_SECRET (never a plain hash).

    Same key + same secret -> same ID in every file. A different secret -> a different ID.
    patient_key should be YOUR canonical identity for a cluster of records (see link_records).
    """
    key_bytes = SECRET if secret is None else secret
    digest = hmac.new(key_bytes, patient_key.encode("utf-8"), hashlib.sha256).digest()
    n = int.from_bytes(digest[:5], "big")
    code = "".join(_ALPHABET[(n >> (5 * i)) & 31] for i in range(6))
    return f"PSN-{code}"


def date_shift_days(patient_key: str, *, secret: bytes | None = None) -> int:
    """Per-patient shift in [-max, +max], never 0. Shift every date of one patient by the
    SAME amount and a 9-day stay stays 9 days."""
    m = int(POLICY.get("date_shift_max_days", 180))
    key_bytes = SECRET if secret is None else secret
    d = hmac.new(key_bytes, b"shift|" + patient_key.encode("utf-8"), hashlib.sha256).digest()
    v = int.from_bytes(d[:4], "big") % (2 * m) - m
    return v if v != 0 else 1


def shift_date(value: dt.date, patient_key: str, *, secret: bytes | None = None) -> dt.date:
    return value + dt.timedelta(days=date_shift_days(patient_key, secret=secret))


def age_band(age: int) -> str:
    """5-year bands by default; the band must CONTAIN the true age."""
    w = int(POLICY.get("age_band_years", 5))
    lo = (age // w) * w
    return f"{lo}-{lo + w - 1}"


# --------------------------------------------------------------------------- detection
# TODO(team): this is the part that wins or loses the event. Ideas, in rough order of value:
#   * column-aware rules: a column named like a name/phone/address is PII whatever it contains
#     (but expect renamed columns on hidden data: "Patient's Name", "Gram/Mohalla", ...);
#   * a name gazetteer in Latin AND Devanagari, transliteration (Mohammad/Mohd/Md./मोहम्मद),
#     honorifics (ji, sahab, didi, श्री), relatives (S/o, D/o, W/o, C/O <name>);
#   * the meaning traps: "C/O fever" is a complaint, "Dr. Ramesh" stays, "Dolo 650", "5 mg",
#     "1-0-1" are doses, "Parkinson's disease" is not a person;
#   * JSON keys, CSV headers, file names and base64 attachments can all hold PII.
PATTERNS = [
    ("PHONE", re.compile(r"(?<!\d)(?:\+?91[\s-]?)?[6-9]\d{4}[\s-]?\d{5}(?!\d)")),
    ("AADHAAR", re.compile(r"(?<!\d)\d{4}[\s-]?\d{4}[\s-]?\d{4}(?!\d)")),
    ("AADHAAR_MASKED", re.compile(r"(?<!\w)[Xx*]{4}[\s-]?[Xx*]{4}[\s-]?\d{4}(?!\d)")),
    ("EMAIL", re.compile(r"[\w.+-]+@[\w-]+\.[\w.]+")),
    ("PAN", re.compile(r"\b[A-Z]{5}\d{4}[A-Z]\b")),
]


_NON_PATIENT_COL_TOKENS = frozenset({
    "doctor", "dr", "physician", "clinician", "surgeon", "nurse", "consultant",
    "staff", "father", "mother", "husband", "wife", "spouse", "relative",
    "guardian", "kin", "hospital", "clinic", "ward", "dept", "department",
    "lab", "drug", "medicine", "test", "procedure", "package", "payer",
    "insurer", "vendor", "facility", "sample", "bill", "invoice", "claim",
    "policy", "order", "visit", "encounter", "abha", "pmjay", "aadhaar",
    "pan", "tax", "trip", "bed",
    "डॉक्टर", "चिकित्सक", "पिता", "माता", "पति", "पत्नी", "अस्पताल",
})

_PATIENT_NAME_PHRASES = frozenset({
    "patient name", "patients name", "pt name", "beneficiary name",
    "subject name", "full name", "rogi naam", "rogi ka naam",
    "mareez naam", "mareez ka naam", "mariz ka naam",
    "रोगी नाम", "रोगी का नाम", "मरीज का नाम", "मरीज़ का नाम",
})

_MRN_EXACT_TOKENS = frozenset({"mrn", "uhid", "crn", "एमआरएन", "यूएचआईडी"})

_MRN_PHRASES = frozenset({
    "medical record number", "medical record no", "medical record id",
    "hospital id", "hospital no", "hospital number",
    "hospital record id", "hospital record no", "hospital record number",
    "patient id", "patient no", "patient number",
    "registration no", "registration number", "reg no", "reg id",
    "अस्पताल आईडी", "रोगी आईडी", "पंजीकरण संख्या",
})

_STRUCTURED_MARKERS = frozenset({
    "[PATIENT_NAME]", "[MRN]", "[RELATIVE_NAME]", "[NAME]", "[INSURANCE_ID]",
    "[DOB]", "[PIN]", "[ADDRESS]", "[VILLAGE]", "[LOCALITY]", "[LANDMARK]", "[HOUSE]",
})

_RELATIVE_KEY_PHRASES = frozenset({
    "relative name", "father name", "fathers name", "mother name", "mothers name",
    "husband name", "husbands name", "wife name", "wifes name", "spouse name",
    "guardian name", "attendant name", "attendant", "next of kin", "caregiver",
    "pita ka naam", "mata ka naam", "pati ka naam", "patni ka naam", "pita pati ka naam",
    "पिता का नाम", "माता का नाम", "पति का नाम", "पत्नी का नाम",
})

_INSURANCE_COL_PHRASES = frozenset({
    "pmjay id", "policy no", "policy number", "insurance id", "insurance no", "payer pan",
})

_NON_NAME_PLACEHOLDERS = frozenset({"none", "nil", "na", "n/a", "self", "-", "--"})

_TEXT_PATIENT_NAME_RX = re.compile(
    r"(?im)(?:^|(?<=[\n,;|]))\s*(?:"
    r"patient'?s?\s+name|pt\.?\s+name|beneficiary\s+name|subject\s+name|"
    r"name\s+of\s+patient|rogi\s+(?:ka\s+)?naam|mareez\s+(?:ka\s+)?naam|"
    r"mariz\s+(?:ka\s+)?naam|मरीज़\s+का\s+नाम|मरीज\s+का\s+नाम|रोगी\s+(?:का\s+)?नाम|नाम"
    r")\s*[:\-]\s*([^\n,;|]+)"
)

_TEXT_RELATIVE_LABEL_RX = re.compile(
    r"(?im)(?:^|(?<=[\n,;|]))\s*(?:"
    r"father'?s?\s+name|mother'?s?\s+name|husband'?s?\s+name|wife'?s?\s+name|"
    r"spouse\s+name|relative\s+name|guardian\s+name|next\s+of\s+kin|"
    r"attendant(?:\s+name)?|caregiver|"
    r"pita(?:\s*/\s*pati)?\s+ka\s+naam|mata\s+ka\s+naam|pati\s+ka\s+naam|patni\s+ka\s+naam|"
    r"पिता\s+का\s+नाम|माता\s+का\s+नाम|पति\s+का\s+नाम|पत्नी\s+का\s+नाम|"
    r"अभिभावक\s+का\s+नाम|परिजन\s+का\s+नाम"
    r")\s*[:\-]\s*([^\n,;|(]+)"
)

_TEXT_RELATIVE_INLINE_RX = re.compile(
    r"(?i)\b(?:S/O|D/O|W/O|S\.O\.|D\.O\.|W\.O\.|"
    r"son\s+of|daughter\s+of|wife\s+of|husband\s+of)\s*[:\-]?\s*([^\n,;|.]+)"
)

_TEXT_MRN_RX = re.compile(
    r"(?im)(?:^|(?<=[\n,;|]))\s*(?:"
    r"uhid|mrn|crn|hospital\s+id|patient\s+id|"
    r"reg(?:istration)?\.?\s*(?:no|id|number)\.?|"
    r"पंजीकरण\s*(?:सं\.?|संख्या)|यूएचआईडी|एमआरएन|अस्पताल\s+आईडी"
    r")\s*[:\-]\s*([A-Z0-9\u0900-\u097F][A-Z0-9\u0900-\u097F\-/]{1,})"
)

_TEXT_DOB_REDACT_RX = re.compile(
    r"(?im)(?:^|(?<=[\n,;|]))\s*(?:dob|date\s+of\s+birth|janm\s+tithi|जन्म\s*तिथि)\s*[:\-]\s*([^\n,;|]+)"
)
_TEXT_ADDR_REDACT_RX = re.compile(
    r"(?im)(?:^|(?<=[\n,;|]))\s*(?:address(?:\s*\([^)\n]+\))?|pata|पता)\s*[:\-]\s*([^\n;|]+)"
)
_TEXT_EVENT_DATE_RX = re.compile(
    r"(?im)^(\s*(?:date\s+of\s+admission|date\s+of\s+discharge|admission\s+date|discharge\s+date|"
    r"भर्ती\s+की\s+तारीख|छुट्टी\s+की\s+तारीख)\s*[:\-]\s*)([^\n,;|]+)"
)

_LOCATION_COL_MAP = {
    "address": "ADDRESS", "pata": "ADDRESS", "street": "ADDRESS", "पता": "ADDRESS",
    "village": "VILLAGE", "village mohalla": "VILLAGE", "gaon": "VILLAGE", "गांव": "VILLAGE",
    "locality": "LOCALITY", "mohalla": "LOCALITY",
    "landmark": "LANDMARK",
    "house": "HOUSE", "house no": "HOUSE",
    "pin": "PIN", "pin code": "PIN", "pincode": "PIN", "zip": "PIN", "postalcode": "PIN",
}
_EVENT_DATE_PHRASES = frozenset({
    "admission date", "discharge date", "reg date", "registration date",
    "collected on", "reported on", "collected", "visit date",
    "date of admission", "date of discharge", "registered mm dd yyyy",
})


def _classify_qi_col(header: str) -> str | None:
    """Classify a CSV/TSV column for Phase 5B QI/PII handling."""
    phrase, tokens = _normalize_header(header)
    if phrase in _LOCATION_COL_MAP:
        return _LOCATION_COL_MAP[phrase]
    if "dob" in tokens or phrase in {"date of birth", "janm tithi"}:
        return "DOB"
    if phrase in {"age", "umar", "उम्र"}:
        return "AGE"
    if phrase in {"age sex", "age gender"}:
        return "AGE_SEX"
    if phrase in _EVENT_DATE_PHRASES or phrase.startswith("registered "):
        return "EVENT_DATE_MDY" if "mm/dd" in header.lower() else "EVENT_DATE"
    return None


def _shift_date_str(val: str, gid: str, *, mm_dd_first: bool = False, secret: bytes | None = None) -> tuple[str, bool]:
    s = val.strip()
    if not s:
        return val, False
    fmts = ("%Y-%m-%d", "%m/%d/%Y", "%m-%d-%Y") if mm_dd_first else ("%Y-%m-%d", "%d/%m/%Y", "%d-%m-%Y")
    for fmt in fmts:
        try:
            d = dt.datetime.strptime(s[:10], fmt).date()
            shifted = shift_date(d, gid, secret=secret).strftime(fmt)
            return shifted + s[10:], True
        except ValueError:
            continue
    return val, False


def _band_age_str(val: str) -> tuple[str, bool]:
    s = val.strip()
    m = re.fullmatch(r"(\d{1,3})(?:\s*(?:y|yr|yrs|years))?", s, re.IGNORECASE)
    if not m:
        return val, False
    age = int(m.group(1))
    if not (0 <= age <= 120):
        return val, False
    return age_band(age), True


def _band_age_sex_str(val: str) -> tuple[str, bool]:
    s = val.strip()
    m = re.fullmatch(r"(\d{1,3})\s*([/,\-\s])\s*([A-Za-z]+)", s)
    if not m:
        return val, False
    age = int(m.group(1))
    if not (0 <= age <= 120):
        return val, False
    return f"{age_band(age)}{m.group(2)}{m.group(3)}", True


_TEXT_INSURANCE_RX = re.compile(
    r"(?im)(?:^|(?<=[\n,;|]))\s*(?:insurance\s+id|pmjay\s+id|policy\s+(?:no|number)\.?)\s*[:\-]\s*([A-Z0-9][A-Z0-9\-/]{2,})"
)

_INLINE_FIELD_STOP_RX = re.compile(
    r"\s+(?:\b(?:R/O|C/O|aged|age|sex|gender|dob|uhid|mrn|opd|ipd|ward|bed|"
    r"bp|hr|spo2|temp|wt|ht|yr|yrs|years|from|at|resident|mobile|phone|ph|address)\b"
    r"(?=[\s:/\d]|$)|\d)",
    re.IGNORECASE,
)


def _normalize_header(header: str) -> tuple[str, list[str]]:
    """Return (normalized_phrase, tokens) for a copy of a column header."""
    cleaned = re.sub(r"['’]s\b", "s", header.strip().casefold())
    tokens = [t for t in re.split(r"[\s_./\\,:;|()\[\]-]+", cleaned) if t]
    return " ".join(tokens), tokens


def classify_csv_column(header: str) -> str | None:
    """Classify a CSV/TSV column header as PATIENT_NAME, MRN, or None."""
    phrase, tokens = _normalize_header(header)
    if not tokens:
        return None
    token_set = set(tokens)
    if phrase in _PATIENT_NAME_PHRASES:
        return "PATIENT_NAME"
    if phrase in _MRN_PHRASES or (token_set & _MRN_EXACT_TOKENS):
        return "MRN"
    if phrase in _INSURANCE_COL_PHRASES:
        return "INSURANCE_ID"
    if token_set & _NON_PATIENT_COL_TOKENS:
        return None
    if ("name" in token_set or "naam" in token_set or "नाम" in token_set) and (
        token_set & {"patient", "patients", "pt", "beneficiary", "subject", "rogi", "mareez", "mariz", "रोगी", "मरीज", "मरीज़"}
    ):
        return "PATIENT_NAME"
    return None


def redact_structured_cell(cell: str, kind: str) -> str:
    """Redact a populated cell in a classified PII column, preserving blanks and markers."""
    stripped = cell.strip()
    if not stripped or stripped in _STRUCTURED_MARKERS:
        return cell
    Stats.identifiers += 1
    return f"[{kind}]"


class Stats:
    identifiers = 0
    records = 0
    linked = 0
    generalized = 0
    suppressed = 0


def classify_json_field(key: str, in_patient_ctx: bool) -> str | None:
    """Classify an ordinary JSON key as PATIENT_NAME, MRN, RELATIVE_NAME, or None."""
    kind = classify_csv_column(key)
    if kind is not None:
        return kind
    phrase, _ = _normalize_header(key)
    if phrase in _RELATIVE_KEY_PHRASES:
        return "RELATIVE_NAME"
    if in_patient_ctx and phrase in {"name", "full name", "naam", "नाम"}:
        return "PATIENT_NAME"
    return None


def _trim_value_span(text: str, start: int, end: int, *, stop_inline: bool = False) -> tuple[int, int] | None:
    val = text[start:end]
    if stop_inline:
        m = _INLINE_FIELD_STOP_RX.search(val)
        if m:
            end = start + m.start()
            val = text[start:end]
    stripped = val.strip()
    if not stripped or stripped.casefold() in _NON_NAME_PLACEHOLDERS or stripped in _STRUCTURED_MARKERS:
        return None
    lead = len(val) - len(val.lstrip())
    trail = len(val) - len(val.rstrip())
    return start + lead, end - trail


def find_text_pii(text: str) -> list[tuple[int, int, str]]:
    """Extract non-overlapping (start, end, kind) PII spans from text without mutating it."""
    candidates: list[tuple[int, int, str]] = []
    for rx, kind, stop_inline in (
        (_TEXT_PATIENT_NAME_RX, "PATIENT_NAME", True),
        (_TEXT_RELATIVE_LABEL_RX, "RELATIVE_NAME", True),
        (_TEXT_RELATIVE_INLINE_RX, "RELATIVE_NAME", True),
        (_TEXT_MRN_RX, "MRN", False),
        (_TEXT_DOB_REDACT_RX, "DOB", False),
        (_TEXT_ADDR_REDACT_RX, "ADDRESS", False),
        (_TEXT_INSURANCE_RX, "INSURANCE_ID", False),
    ):
        for m in rx.finditer(text):
            span = _trim_value_span(text, m.start(1), m.end(1), stop_inline=stop_inline)
            if span is not None:
                candidates.append((span[0], span[1], kind))
    for kind, rx in PATTERNS:
        for m in rx.finditer(text):
            candidates.append((m.start(), m.end(), kind))

    candidates.sort(key=lambda s: (s[0], -(s[1] - s[0])))
    selected: list[tuple[int, int, str]] = []
    last_end = -1
    for start, end, kind in candidates:
        if start >= last_end:
            selected.append((start, end, kind))
            last_end = end
    return selected


def clean_text(text: str) -> str:
    """Replace detected identifiers with typed placeholders."""
    spans = find_text_pii(text)
    if not spans:
        return text
    parts: list[str] = []
    pos = 0
    for start, end, kind in spans:
        parts.append(text[pos:start])
        parts.append(f"[{kind}]")
        pos = end
    parts.append(text[pos:])
    Stats.identifiers += len(spans)
    return "".join(parts)


_METADATA_CONTAINER_KEYS = frozenset({"_export_meta", "meta", "metadata", "export_meta"})
_PATH_VALUE_KEYS = frozenset({"source_path", "input_path", "file_path", "filepath", "filename", "file_name"})
_META_USER_KEYS = frozenset({"exported_by", "author", "user", "operator", "generated_by", "created_by"})
_KEY_CONTAINER_KINDS = {
    "by_name": "PATIENT_NAME",
    "by_patient_name": "PATIENT_NAME",
    "by_uhid": "MRN",
    "by_mrn": "MRN",
    "by_phone": "PHONE",
}
_MAX_EMBEDDED_B64_LEN = 262_144
_MAX_EMBEDDED_DEPTH = 4

_PATH_ID_TOKEN_RX = re.compile(
    r"(?:^|[_\-/])(?:UHID|MRN|CRN|SNJ|JJH|DHH|ADM|IPD|OPD)[-_]?(?=[A-Z0-9-]*\d)[A-Z0-9-]{3,}",
    re.IGNORECASE,
)
_PATH_LONG_DIGITS_RX = re.compile(r"(?<!\d)\d{6,}(?!\d)")
_PATH_NAME_PREFIX_RX = re.compile(r"^(?:discharge_summary|patient_record|opd_note|summary)_", re.IGNORECASE)


def _component_has_pii(comp: str) -> bool:
    if find_text_pii(comp):
        return True
    if _PATH_ID_TOKEN_RX.search(comp) or _PATH_LONG_DIGITS_RX.search(comp):
        return True
    if _PATH_NAME_PREFIX_RX.match(comp):
        return True
    return False


def sanitize_rel_path(rel: str, used_paths: set[str]) -> str:
    """Return a deterministic, collision-safe relative path with PII components replaced."""
    parts = rel.split("/")
    filename = parts[-1]
    dot_idx = filename.rfind(".")
    stem, ext = (filename[:dot_idx], filename[dot_idx:]) if dot_idx > 0 else (filename, "")

    new_dirs = []
    for idx, d in enumerate(parts[:-1]):
        if _component_has_pii(d):
            h = hashlib.sha256(f"{rel}:dir:{idx}:{d}".encode("utf-8")).hexdigest()[:8]
            new_dirs.append(f"dir_{h}")
        else:
            new_dirs.append(d)

    if _component_has_pii(stem):
        h = hashlib.sha256(f"{rel}:file".encode("utf-8")).hexdigest()[:10]
        new_name = f"doc_{h}{ext}"
    else:
        new_name = filename

    candidate = "/".join([*new_dirs, new_name]) if new_dirs else new_name
    if candidate in used_paths:
        base_stem, base_ext = (new_name[:new_name.rfind(".")], new_name[new_name.rfind("."):]) if "." in new_name else (new_name, "")
        n = 2
        while True:
            alt_name = f"{base_stem}_{n}{base_ext}"
            alt = "/".join([*new_dirs, alt_name]) if new_dirs else alt_name
            if alt not in used_paths:
                candidate = alt
                break
            n += 1
    used_paths.add(candidate)
    return candidate


def _unique_key(out: dict, key: str) -> str:
    if key not in out:
        return key
    n = 2
    while f"{key}_{n}" in out:
        n += 1
    return f"{key}_{n}"


def _sanitize_header_cell(h: str, idx: int, seen: set[str]) -> str:
    cleaned = clean_text(h)
    if cleaned == h and _component_has_pii(h) and classify_csv_column(h) is None:
        cleaned = f"col_{idx}"
        Stats.identifiers += 1
    if cleaned in seen:
        n = 2
        while f"{cleaned}_{n}" in seen:
            n += 1
        cleaned = f"{cleaned}_{n}"
    seen.add(cleaned)
    return cleaned


def _sanitize_embedded_b64(val: str, content_type: str, depth: int) -> str:
    if len(val) > _MAX_EMBEDDED_B64_LEN or depth >= _MAX_EMBEDDED_DEPTH:
        return "[UNSUPPORTED_ATTACHMENT]"
    ct = content_type.lower().split(";", 1)[0].strip()
    if ct and not (ct.startswith("text/") or ct in ("application/json", "application/xml")):
        return "[UNSUPPORTED_ATTACHMENT]"
    try:
        raw = base64.b64decode(val, validate=True)
    except (binascii.Error, ValueError):
        return "[MALFORMED_ATTACHMENT]"
    decoded = decode(raw)
    if decoded is None:
        return "[MALFORMED_ATTACHMENT]"
    if ct == "application/json":
        try:
            nested = json.loads(decoded)
            cleaned = json.dumps(clean_value(nested, is_fhir=False, depth=depth + 1), ensure_ascii=False)
            return base64.b64encode(cleaned.encode("utf-8")).decode("ascii")
        except (ValueError, RecursionError):
            return "[MALFORMED_ATTACHMENT]"
    cleaned_text = clean_text(decoded)
    return base64.b64encode(cleaned_text.encode("utf-8")).decode("ascii")


def clean_value(
    v,
    *,
    is_fhir: bool = False,
    in_patient_ctx: bool = False,
    in_meta_ctx: bool = False,
    key_kind: str | None = None,
    depth: int = 0,
    gid: str | None = None,
    secret: bytes | None = None,
    gen_flag: list[bool] | None = None,
):
    if isinstance(v, str):
        return clean_text(v)
    if isinstance(v, list):
        return [
            clean_value(
                x,
                is_fhir=is_fhir,
                in_patient_ctx=in_patient_ctx,
                in_meta_ctx=in_meta_ctx,
                depth=depth,
                gid=gid,
                secret=secret,
                gen_flag=gen_flag,
            )
            for x in v
        ]
    if isinstance(v, dict):
        if is_fhir:
            # FHIR Bundle path preserved for Phase 6 hardening
            return {clean_text(k): clean_value(x, is_fhir=True, depth=depth) for k, x in v.items()}
        out = {}
        is_attachment = "data" in v and isinstance(v.get("data"), str) and ("contentType" in v or "mimeType" in v)
        att_ct = str(v.get("contentType") or v.get("mimeType") or "") if is_attachment else ""
        for k, x in v.items():
            k_fold = k.casefold()
            if key_kind is not None:
                Stats.identifiers += 1
                new_k = _unique_key(out, f"[{key_kind}]")
            else:
                sanitized_k = clean_text(k)
                if sanitized_k == k and _component_has_pii(k) and classify_json_field(k, in_patient_ctx) is None:
                    sanitized_k = "[REDACTED_KEY]"
                    Stats.identifiers += 1
                new_k = _unique_key(out, sanitized_k)

            child_ctx = in_patient_ctx or (k_fold in {"patient", "patients", "beneficiary", "rogi", "mareez"})
            child_meta = in_meta_ctx or (k_fold in _METADATA_CONTAINER_KEYS)
            child_key_kind = _KEY_CONTAINER_KINDS.get(k_fold)
            field_kind = classify_json_field(k, in_patient_ctx)
            qi_kind = _classify_qi_col(k) if not child_meta else None

            if is_attachment and k == "data" and isinstance(x, str):
                out[new_k] = _sanitize_embedded_b64(x, att_ct, depth)
            elif child_meta and k_fold in _PATH_VALUE_KEYS and isinstance(x, str):
                out[new_k] = sanitize_rel_path(x.replace("\\", "/"), set())
                if out[new_k] != x.replace("\\", "/"):
                    Stats.identifiers += 1
            elif child_meta and k_fold in _META_USER_KEYS and isinstance(x, str):
                out[new_k] = redact_structured_cell(x, "REDACTED")
            elif isinstance(x, str) and field_kind is not None:
                out[new_k] = redact_structured_cell(x, field_kind)
            elif isinstance(x, str) and qi_kind in _LOCATION_COL_MAP.values() or (isinstance(x, str) and qi_kind == "DOB"):
                out[new_k] = redact_structured_cell(x, qi_kind)
            elif isinstance(x, str) and qi_kind == "AGE":
                banded, changed = _band_age_str(x)
                out[new_k] = banded
                if changed and gen_flag is not None:
                    gen_flag[0] = True
            elif isinstance(x, str) and qi_kind in ("EVENT_DATE", "EVENT_DATE_MDY") and gid is not None:
                shifted, changed = _shift_date_str(x, gid, mm_dd_first=(qi_kind == "EVENT_DATE_MDY"), secret=secret)
                out[new_k] = shifted
                if changed and gen_flag is not None:
                    gen_flag[0] = True
            else:
                out[new_k] = clean_value(
                    x,
                    is_fhir=False,
                    in_patient_ctx=child_ctx,
                    in_meta_ctx=child_meta,
                    key_kind=child_key_kind,
                    depth=depth,
                    gid=gid,
                    secret=secret,
                    gen_flag=gen_flag,
                )
        return out
    return v  # numbers, booleans, null keep their type


# --------------------------------------------------------------------------- linkage
# --------------------------------------------------------------------------- linkage (Phase 4)
_HONORIFIC_RX = re.compile(
    r"\b(?:shri|smt|kumari|mr|mrs|ms|miss|dr|श्री|श्रीमती|कुमारी|जी|ji|sahab)\b\.?",
    re.IGNORECASE,
)
_KNOWN_ISSUERS = {
    "arogya": "arogya",
    "dhhardoi": "dhhardoi",
    "dhh": "dhhardoi",
    "jeevanjyoti": "jeevanjyoti",
    "jjh": "jjh",
    "sanjeevani": "sanjeevani",
    "snj": "sanjeevani",
}
_MRN_PREFIX_ISSUER_RX = re.compile(r"^(SNJ|JJH|DHH|ADM)[-_]?\d", re.IGNORECASE)
_ABHA_RX = re.compile(r"(?<!\d)(\d{2}[-\s]?\d{4}[-\s]?\d{4}[-\s]?\d{4})(?!\d)")
_TXT_DOB_RX = re.compile(r"(?im)(?:^|[\n,;|])\s*(?:dob|date\s+of\s+birth|janm\s+tithi|जन्म\s*तिथि)\s*[:\-]\s*([^\n,;|]+)")
_TXT_SEX_RX = re.compile(r"(?im)(?:^|[\n,;|])\s*(?:sex|gender|ling|लिंग)\s*[:\-]\s*([^\n,;|]+)")
_MAX_BUCKET_SIZE = 20


@dataclass(frozen=True)
class RecordEvidence:
    """In-memory identity clues extracted from one source record prior to redaction."""

    rec_key: tuple[str, str]  # (source_rel, orig_loc)
    name_norm: str = ""
    name_tokens: frozenset[str] = frozenset()
    scoped_mrns: frozenset[tuple[str, str]] = frozenset()
    aadhaar: str = ""
    abha: str = ""
    phone: str = ""
    email: str = ""
    dob: str = ""
    sex: str = ""
    relative_norm: str = ""


def _has_deva(s: str) -> bool:
    return any("\u0900" <= ch <= "\u097f" for ch in s)


def _norm_name(val: str) -> tuple[str, frozenset[str]]:
    s = val.strip()
    if not s or s in _STRUCTURED_MARKERS or s.casefold() in _NON_NAME_PLACEHOLDERS:
        return "", frozenset()
    s = _HONORIFIC_RX.sub(" ", s.casefold())
    tokens = [t for t in re.split(r"[\s,.;:/()\-]+", s) if t]
    return " ".join(tokens), frozenset(tokens)


def _norm_phone(val: str) -> str:
    digits = re.sub(r"\D", "", val)
    if len(digits) == 12 and digits.startswith("91"):
        digits = digits[2:]
    elif len(digits) == 11 and digits.startswith("0"):
        digits = digits[1:]
    return digits if len(digits) == 10 and digits[0] in "6789" else ""


def _norm_aadhaar(val: str) -> str:
    if "x" in val.lower() or "*" in val:
        return ""
    digits = re.sub(r"\D", "", val)
    return digits if len(digits) == 12 else ""


def _norm_abha(val: str) -> str:
    digits = re.sub(r"\D", "", val)
    return digits if len(digits) == 14 else ""


def _norm_email(val: str) -> str:
    s = val.strip().casefold()
    return s if "@" in s and "." in s.split("@", 1)[-1] else ""


def _norm_dob(val: str, *, mm_dd_first: bool = False) -> str:
    s = val.strip()
    if not s or s in _STRUCTURED_MARKERS:
        return ""
    for fmt in (("%Y-%m-%d",), ("%m/%d/%Y", "%m-%d-%Y") if mm_dd_first else ("%d/%m/%Y", "%d-%m-%Y")):
        for f in fmt:
            try:
                return dt.datetime.strptime(s[:10], f).strftime("%Y-%m-%d")
            except ValueError:
                pass
    for f in ("%d/%m/%Y", "%d-%m-%Y", "%Y/%m/%d"):
        try:
            return dt.datetime.strptime(s[:10], f).strftime("%Y-%m-%d")
        except ValueError:
            pass
    return ""


def _norm_sex(val: str) -> str:
    s = val.strip().casefold()
    if not s:
        return ""
    if s in {"m", "male", "पुरुष"} or s.startswith("m/"):
        return "M"
    if s in {"f", "female", "महिला", "स्त्री"} or s.startswith("f/"):
        return "F"
    if s in {"o", "other", "अन्य"}:
        return "O"
    return ""


def _infer_issuer(rel: str, explicit: str = "", mrn_val: str = "") -> str:
    if explicit:
        norm = re.sub(r"[^a-z0-9]+", "", explicit.casefold())
        for k, v in _KNOWN_ISSUERS.items():
            if k in norm:
                return v
        return f"org:{norm}" if norm else ""
    stem = rel.lower()
    for k, v in _KNOWN_ISSUERS.items():
        if re.search(rf"(?:^|[/_\-]){re.escape(k)}(?:[/_\-.]|$)", stem):
            return v
    if mrn_val:
        m = _MRN_PREFIX_ISSUER_RX.match(mrn_val.strip())
        if m:
            return _KNOWN_ISSUERS.get(m.group(1).lower(), m.group(1).lower())
    return ""


def _norm_mrn(val: str) -> str:
    s = re.sub(r"\s+", "", val.strip()).upper()
    if not s or s in _STRUCTURED_MARKERS or s.casefold() in _NON_NAME_PLACEHOLDERS:
        return ""
    return s


def _classify_evidence_col(header: str) -> str | None:
    kind = classify_csv_column(header)
    if kind:
        return kind
    phrase, tokens = _normalize_header(header)
    tset = set(tokens)
    if phrase in {"first name", "firstname", "given name"}:
        return "FIRST_NAME"
    if phrase in {"last name", "lastname", "surname", "family name"}:
        return "LAST_NAME"
    if phrase in _RELATIVE_KEY_PHRASES or (tset & {"guardian", "father", "mother", "spouse", "pita", "pati"}):
        return "RELATIVE_NAME"
    if tset & {"phone", "mobile", "contact", "tel"}:
        return "PHONE"
    if tset & {"aadhaar", "aadhar"}:
        return "AADHAAR"
    if "abha" in tset:
        return "ABHA"
    if "email" in tset:
        return "EMAIL"
    if "dob" in tset or phrase in {"date of birth", "janm tithi"} or ("dob" in phrase and "mm" in phrase):
        return "DOB_MDY" if "mm/dd" in header.lower() else "DOB"
    if tset & {"sex", "gender", "ling"}:
        return "SEX"
    if phrase in {"age sex", "age gender"}:
        return "AGE_SEX"
    return None


def extract_csv_evidences(text: str, delimiter: str, rel: str) -> list[RecordEvidence]:
    rows = list(csv.reader(io.StringIO(text, newline=""), delimiter=delimiter))
    if not rows:
        return []
    header, body = rows[0], rows[1:]
    col_roles = [_classify_evidence_col(h) for h in header]
    out: list[RecordEvidence] = []
    for i, row in enumerate(body):
        vals: dict[str, list[str]] = defaultdict(list)
        for idx, cell in enumerate(row):
            if idx < len(col_roles) and col_roles[idx] and cell.strip():
                vals[col_roles[idx]].append(cell.strip())
        raw_name = " ".join(vals.get("PATIENT_NAME", []))
        if not raw_name and (vals.get("FIRST_NAME") or vals.get("LAST_NAME")):
            raw_name = " ".join(vals.get("FIRST_NAME", []) + vals.get("LAST_NAME", []))
        name_norm, name_tokens = _norm_name(raw_name)
        mrns: set[tuple[str, str]] = set()
        for mval in vals.get("MRN", []):
            mrn_n = _norm_mrn(mval)
            issuer = _infer_issuer(rel, mrn_val=mrn_n)
            if mrn_n and issuer:
                mrns.add((issuer, mrn_n))
        dob = ""
        if vals.get("DOB_MDY"):
            dob = _norm_dob(vals["DOB_MDY"][0], mm_dd_first=True)
        elif vals.get("DOB"):
            dob = _norm_dob(vals["DOB"][0])
        sex = _norm_sex(vals["SEX"][0]) if vals.get("SEX") else ""
        if not sex and vals.get("AGE_SEX"):
            parts = re.split(r"[\s/]+", vals["AGE_SEX"][0])
            for p in parts:
                sx = _norm_sex(p)
                if sx:
                    sex = sx
                    break
        rel_norm, _ = _norm_name(" ".join(vals.get("RELATIVE_NAME", [])))
        out.append(RecordEvidence(
            rec_key=(rel, f"row:{i}"),
            name_norm=name_norm,
            name_tokens=name_tokens,
            scoped_mrns=frozenset(mrns),
            aadhaar=_norm_aadhaar(vals["AADHAAR"][0]) if vals.get("AADHAAR") else "",
            abha=_norm_abha(vals["ABHA"][0]) if vals.get("ABHA") else "",
            phone=_norm_phone(vals["PHONE"][0]) if vals.get("PHONE") else "",
            email=_norm_email(vals["EMAIL"][0]) if vals.get("EMAIL") else "",
            dob=dob,
            sex=sex,
            relative_norm=rel_norm,
        ))
    return out


def _collect_json_fields(obj, *, in_patient_ctx: bool = False) -> dict[str, list[str]]:
    collected: dict[str, list[str]] = defaultdict(list)
    if isinstance(obj, dict):
        for k, v in obj.items():
            kf = k.casefold()
            child_ctx = in_patient_ctx or (kf in {"patient", "patients", "beneficiary", "rogi", "mareez"})
            if isinstance(v, (str, int, float)) and not isinstance(v, bool):
                role = classify_json_field(k, in_patient_ctx) or _classify_evidence_col(k)
                if role:
                    collected[role].append(str(v))
            elif isinstance(v, (dict, list)):
                sub = _collect_json_fields(v, in_patient_ctx=child_ctx)
                for sk, sv in sub.items():
                    collected[sk].extend(sv)
    elif isinstance(obj, list):
        for item in obj:
            sub = _collect_json_fields(item, in_patient_ctx=in_patient_ctx)
            for sk, sv in sub.items():
                collected[sk].extend(sv)
    return collected


def extract_fhir_evidences(data: dict, rel: str) -> list[RecordEvidence]:
    """Extract identity evidence from a single-Patient FHIR Bundle; abstain on multi-patient or invalid."""
    entries = data.get("entry")
    if not isinstance(entries, list):
        return []
    patients = [
        e["resource"] for e in entries
        if isinstance(e, dict) and isinstance(e.get("resource"), dict)
        and e["resource"].get("resourceType") == "Patient"
    ]
    if len(patients) != 1:
        return []
    pat = patients[0]
    orgs = [
        e["resource"].get("name", "") for e in entries
        if isinstance(e, dict) and isinstance(e.get("resource"), dict)
        and e["resource"].get("resourceType") == "Organization"
        and isinstance(e["resource"].get("name"), str)
    ]
    explicit_issuer = orgs[0] if orgs else ""

    raw_names = []
    for nm in pat.get("name", []) if isinstance(pat.get("name"), list) else []:
        if isinstance(nm, dict):
            if isinstance(nm.get("text"), str) and nm["text"].strip():
                raw_names.append(nm["text"].strip())
            else:
                parts = [g for g in (nm.get("given") or []) if isinstance(g, str)]
                if isinstance(nm.get("family"), str):
                    parts.append(nm["family"])
                if parts:
                    raw_names.append(" ".join(parts))
    name_norm, name_tokens = _norm_name(raw_names[0]) if raw_names else ("", frozenset())

    mrns: set[tuple[str, str]] = set()
    aadhaar, abha = "", ""
    for ident in pat.get("identifier", []) if isinstance(pat.get("identifier"), list) else []:
        if not isinstance(ident, dict) or not isinstance(ident.get("value"), str):
            continue
        val = ident["value"].strip()
        sys_str = str(ident.get("system", "")).lower()
        type_str = json.dumps(ident.get("type", "")).lower()
        if "aadhaar" in sys_str or "aadhaar" in type_str:
            aadhaar = aadhaar or _norm_aadhaar(val)
        elif "abha" in sys_str or "ndhm" in sys_str or "abha" in type_str:
            abha = abha or _norm_abha(val)
        else:
            mrn_n = _norm_mrn(val)
            issuer = _infer_issuer(rel, explicit=explicit_issuer, mrn_val=mrn_n)
            if mrn_n and issuer:
                mrns.add((issuer, mrn_n))

    phone, email = "", ""
    for tc in pat.get("telecom", []) if isinstance(pat.get("telecom"), list) else []:
        if not isinstance(tc, dict) or not isinstance(tc.get("value"), str):
            continue
        sys_tc = str(tc.get("system", "")).lower()
        if sys_tc == "phone" or (not sys_tc and _norm_phone(tc["value"])):
            phone = phone or _norm_phone(tc["value"])
        elif sys_tc == "email" or (not sys_tc and _norm_email(tc["value"])):
            email = email or _norm_email(tc["value"])

    dob = _norm_dob(pat["birthDate"]) if isinstance(pat.get("birthDate"), str) else ""
    sex = _norm_sex(pat["gender"]) if isinstance(pat.get("gender"), str) else ""
    return [RecordEvidence(
        rec_key=(rel, "doc"),
        name_norm=name_norm,
        name_tokens=name_tokens,
        scoped_mrns=frozenset(mrns),
        aadhaar=aadhaar,
        abha=abha,
        phone=phone,
        email=email,
        dob=dob,
        sex=sex,
    )]


def extract_json_evidences(text: str, rel: str) -> list[RecordEvidence]:
    data = json.loads(text)
    if isinstance(data, dict) and data.get("resourceType") == "Bundle":
        return extract_fhir_evidences(data, rel)
    explicit_issuer = ""
    if isinstance(data, dict):
        meta = data.get("_export_meta")
        if isinstance(meta, dict) and isinstance(meta.get("hospital"), str):
            explicit_issuer = meta["hospital"]
        elif isinstance(data.get("facility"), str):
            explicit_issuer = data["facility"]
        elif isinstance(data.get("hospital"), str):
            explicit_issuer = data["hospital"]

    def _build(obj, loc: str, parent_vals: dict[str, list[str]] | None = None) -> RecordEvidence:
        vals = _collect_json_fields(obj)
        if parent_vals:
            for pk, pv in parent_vals.items():
                if not vals.get(pk):
                    vals[pk] = pv
        name_norm, name_tokens = _norm_name(" ".join(vals.get("PATIENT_NAME", [])))
        mrns: set[tuple[str, str]] = set()
        for mval in vals.get("MRN", []):
            mrn_n = _norm_mrn(mval)
            issuer = _infer_issuer(rel, explicit=explicit_issuer, mrn_val=mrn_n)
            if mrn_n and issuer:
                mrns.add((issuer, mrn_n))
        rel_norm, _ = _norm_name(" ".join(vals.get("RELATIVE_NAME", [])))
        return RecordEvidence(
            rec_key=(rel, loc),
            name_norm=name_norm,
            name_tokens=name_tokens,
            scoped_mrns=frozenset(mrns),
            aadhaar=_norm_aadhaar(vals["AADHAAR"][0]) if vals.get("AADHAAR") else "",
            abha=_norm_abha(vals["ABHA"][0]) if vals.get("ABHA") else "",
            phone=_norm_phone(vals["PHONE"][0]) if vals.get("PHONE") else "",
            email=_norm_email(vals["EMAIL"][0]) if vals.get("EMAIL") else "",
            dob=_norm_dob(vals["DOB"][0]) if vals.get("DOB") else "",
            sex=_norm_sex(vals["SEX"][0]) if vals.get("SEX") else "",
            relative_norm=rel_norm,
        )

    is_doc = not isinstance(data, dict) or not any(
        isinstance(v, list) and v and all(isinstance(x, dict) for x in v) for v in data.values()
    )
    if is_doc:
        return [_build(data, "doc")]
    top_patient_vals = _collect_json_fields({k: v for k, v in data.items() if not isinstance(v, list)}) if isinstance(data, dict) else {}
    out: list[RecordEvidence] = []
    for k, v in data.items():
        if isinstance(v, list) and v and all(isinstance(x, dict) for x in v):
            pointer_key = k.replace("~", "~0").replace("/", "~1")
            for i, item in enumerate(v):
                out.append(_build(item, f"/{pointer_key}/{i}", top_patient_vals))
    return out


def extract_txt_evidence(text: str, rel: str) -> RecordEvidence:
    spans = find_text_pii(text)
    by_kind: dict[str, list[str]] = defaultdict(list)
    for start, end, kind in spans:
        by_kind[kind].append(text[start:end])
    name_norm, name_tokens = _norm_name(by_kind["PATIENT_NAME"][0]) if by_kind.get("PATIENT_NAME") else ("", frozenset())
    mrns: set[tuple[str, str]] = set()
    for mval in by_kind.get("MRN", []):
        mrn_n = _norm_mrn(mval)
        issuer = _infer_issuer(rel, mrn_val=mrn_n)
        if mrn_n and issuer:
            mrns.add((issuer, mrn_n))
    aadhaar = _norm_aadhaar(by_kind["AADHAAR"][0]) if by_kind.get("AADHAAR") else ""
    abha_m = _ABHA_RX.search(text)
    abha = _norm_abha(abha_m.group(1)) if abha_m else ""
    phone = _norm_phone(by_kind["PHONE"][0]) if by_kind.get("PHONE") else ""
    email = _norm_email(by_kind["EMAIL"][0]) if by_kind.get("EMAIL") else ""
    dob_m = _TXT_DOB_RX.search(text)
    dob = _norm_dob(dob_m.group(1)) if dob_m else ""
    sex_m = _TXT_SEX_RX.search(text)
    sex = _norm_sex(sex_m.group(1)) if sex_m else ""
    rel_norm, _ = _norm_name(by_kind["RELATIVE_NAME"][0]) if by_kind.get("RELATIVE_NAME") else ("", frozenset())
    return RecordEvidence(
        rec_key=(rel, "doc"),
        name_norm=name_norm,
        name_tokens=name_tokens,
        scoped_mrns=frozenset(mrns),
        aadhaar=aadhaar,
        abha=abha,
        phone=phone,
        email=email,
        dob=dob,
        sex=sex,
        relative_norm=rel_norm,
    )


def _names_conflict(a_name: str, a_toks: frozenset[str], b_name: str, b_toks: frozenset[str]) -> bool:
    if not a_name or not b_name:
        return False
    if _has_deva(a_name) != _has_deva(b_name):
        return False  # cross-script difference is not a conflict
    if a_name == b_name or (a_toks & b_toks):
        return False
    return True


def _pair_conflicts(a: RecordEvidence, b: RecordEvidence) -> bool:
    if a.aadhaar and b.aadhaar and a.aadhaar != b.aadhaar:
        return True
    if a.abha and b.abha and a.abha != b.abha:
        return True
    if a.sex and b.sex and a.sex != b.sex:
        return True
    if a.dob and b.dob and a.dob != b.dob:
        return True
    if a.scoped_mrns and b.scoped_mrns:
        a_by_iss: dict[str, set[str]] = defaultdict(set)
        for iss, mrn in a.scoped_mrns:
            a_by_iss[iss].add(mrn)
        b_by_iss: dict[str, set[str]] = defaultdict(set)
        for iss, mrn in b.scoped_mrns:
            b_by_iss[iss].add(mrn)
        for iss, b_mrns in b_by_iss.items():
            if iss in a_by_iss and not (a_by_iss[iss] & b_mrns):
                return True
    if _names_conflict(a.name_norm, a.name_tokens, b.name_norm, b.name_tokens):
        return True
    return False


def _score_pair(a: RecordEvidence, b: RecordEvidence) -> int:
    """Return 2 for strong unique ID match, 1 for corroborated contact+demographic match, 0 otherwise."""
    if _pair_conflicts(a, b):
        return 0
    if (a.aadhaar and a.aadhaar == b.aadhaar) or (a.abha and a.abha == b.abha) or (a.scoped_mrns & b.scoped_mrns):
        return 2
    shared_contact = (a.phone and a.phone == b.phone) or (a.email and a.email == b.email)
    if not shared_contact:
        return 0
    if a.dob and b.dob and a.dob == b.dob:
        return 1
    if a.name_norm and b.name_norm and (a.name_norm == b.name_norm or len(a.name_tokens & b.name_tokens) >= 1):
        if a.dob and b.dob:
            return 1  # already checked equality above
        if (a.sex and b.sex and a.sex == b.sex) or (a.relative_norm and b.relative_norm and a.relative_norm == b.relative_norm):
            return 1
    return 0


def resolve_patient_groups(evidences: list[RecordEvidence]) -> dict[tuple[str, str], str | None]:
    """Deterministically cluster records into internal patient groups, abstaining on weak/conflicting evidence."""
    ordered = sorted(evidences, key=lambda e: e.rec_key)
    n = len(ordered)
    if n == 0:
        return {}

    buckets: dict[tuple[str, object], list[int]] = defaultdict(list)
    for idx, ev in enumerate(ordered):
        if ev.aadhaar:
            buckets[("aadhaar", ev.aadhaar)].append(idx)
        if ev.abha:
            buckets[("abha", ev.abha)].append(idx)
        for sm in sorted(ev.scoped_mrns):
            buckets[("mrn", sm)].append(idx)
        if ev.phone:
            buckets[("phone", ev.phone)].append(idx)
        if ev.email:
            buckets[("email", ev.email)].append(idx)

    seen_pairs: set[tuple[int, int]] = set()
    edges: list[tuple[int, tuple[str, str], tuple[str, str], int, int]] = []
    for (kind, _), idxs in buckets.items():
        if len(idxs) < 2:
            continue
        if kind in ("phone", "email") and len(idxs) > _MAX_BUCKET_SIZE:
            continue
        for i_pos in range(len(idxs)):
            for j_pos in range(i_pos + 1, len(idxs)):
                u, v = idxs[i_pos], idxs[j_pos]
                if u > v:
                    u, v = v, u
                if (u, v) in seen_pairs:
                    continue
                seen_pairs.add((u, v))
                tier = _score_pair(ordered[u], ordered[v])
                if tier > 0:
                    edges.append((-tier, ordered[u].rec_key, ordered[v].rec_key, u, v))

    edges.sort()
    parent = list(range(n))
    members: dict[int, list[int]] = {i: [i] for i in range(n)}

    def find(x: int) -> int:
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    for _, _, _, u, v in edges:
        ru, rv = find(u), find(v)
        if ru == rv:
            continue
        # Group-level conflict check prevents weak bridges from merging conflicting clusters
        if any(_pair_conflicts(ordered[mu], ordered[mv]) for mu in members[ru] for mv in members[rv]):
            continue
        if ru > rv:
            ru, rv = rv, ru
        parent[rv] = ru
        members[ru].extend(members.pop(rv))

    groups: list[list[int]] = [sorted(g, key=lambda idx: ordered[idx].rec_key) for g in members.values() if len(g) >= 2]
    groups.sort(key=lambda g: ordered[g[0]].rec_key)

    mapping: dict[tuple[str, str], str | None] = {ev.rec_key: None for ev in ordered}
    for g_idx, g in enumerate(groups, start=1):
        gid = f"GRP-{g_idx:04d}"
        for idx in g:
            mapping[ordered[idx].rec_key] = gid
    return mapping


def link_records(_record_text: str):
    """Legacy per-record stub; Phase 4 uses extract_* + resolve_patient_groups."""
    return None


# --------------------------------------------------------------------------- I/O
def decode(raw: bytes) -> str | None:
    if raw.startswith(b"\xef\xbb\xbf"):
        return raw[3:].decode("utf-8", errors="strict").lstrip("\ufeff")
    if raw.startswith((b"\xff\xfe", b"\xfe\xff")):
        return raw.decode("utf-16").lstrip("\ufeff")
    for enc in ("utf-8", "cp1252"):
        try:
            return raw.decode(enc).lstrip("\ufeff")
        except UnicodeDecodeError:
            continue
    return None


def assign_group_pseudonyms(
    internal_groups: dict[tuple[str, str], str | None],
    *,
    secret: bytes | None = None,
) -> dict[str, str]:
    """Assign one collision-free PSN per internal patient group."""
    gids = sorted({gid for gid in internal_groups.values() if gid is not None})
    used_psns: set[str] = set()
    mapping: dict[str, str] = {}
    for gid in gids:
        psn = pseudonym(gid, secret=secret)
        n = 1
        while psn in used_psns:
            psn = pseudonym(f"{gid}|{n}", secret=secret)
            n += 1
        used_psns.add(psn)
        mapping[gid] = psn
    return mapping


def _inject_json_pid(obj, pid: str) -> bool:
    """Inject pid into an existing MRN (preferred) or PATIENT_NAME field inside obj."""
    for target_marker in ("[MRN]", "[PATIENT_NAME]"):
        if _replace_first_marker(obj, target_marker, pid):
            return True
    return False


def _replace_first_marker(obj, marker: str, pid: str) -> bool:
    if isinstance(obj, dict):
        for k, v in obj.items():
            if v == marker:
                obj[k] = pid
                return True
        for v in obj.values():
            if isinstance(v, (dict, list)) and _replace_first_marker(v, marker, pid):
                return True
    elif isinstance(obj, list):
        for idx, item in enumerate(obj):
            if item == marker:
                obj[idx] = pid
                return True
            if isinstance(item, (dict, list)) and _replace_first_marker(item, marker, pid):
                return True
    return False


def process_csv(
    text: str,
    delimiter: str,
    rel: str,
    records: list,
    *,
    orig_rel: str | None = None,
    internal_groups: dict[tuple[str, str], str | None] | None = None,
    group_psns: dict[str, str] | None = None,
    secret: bytes | None = None,
) -> str:
    rows = list(csv.reader(io.StringIO(text, newline=""), delimiter=delimiter))
    if not rows:
        return ""
    header, body = rows[0], rows[1:]
    col_kinds = [classify_csv_column(h) for h in header]
    qi_kinds = [_classify_qi_col(h) for h in header]
    mrn_cols = [idx for idx, k in enumerate(col_kinds) if k == "MRN"]
    name_cols = [idx for idx, k in enumerate(col_kinds) if k == "PATIENT_NAME"]
    id_col_idx = mrn_cols[0] if mrn_cols else (name_cols[0] if name_cols else None)

    seen_headers: set[str] = set()
    safe_header = [_sanitize_header_cell(h, idx, seen_headers) for idx, h in enumerate(header)]
    buf = io.StringIO()
    w = csv.writer(buf, delimiter=delimiter, lineterminator="\n")
    w.writerow(safe_header)
    src_rel = rel if orig_rel is None else orig_rel
    for i, row in enumerate(body):
        gid = internal_groups.get((src_rel, f"row:{i}")) if internal_groups else None
        pid = group_psns.get(gid) if (gid and group_psns) else None
        cleaned_row = []
        row_generalized = False
        for idx, c in enumerate(row):
            ck = col_kinds[idx] if idx < len(col_kinds) else None
            qk = qi_kinds[idx] if idx < len(qi_kinds) else None
            if ck is not None:
                cleaned_row.append(redact_structured_cell(c, ck))
            elif qk in _LOCATION_COL_MAP.values() or qk == "DOB":
                cleaned_row.append(redact_structured_cell(c, qk))
            elif qk == "AGE":
                val, changed = _band_age_str(c)
                cleaned_row.append(val)
                row_generalized = row_generalized or changed
            elif qk == "AGE_SEX":
                val, changed = _band_age_sex_str(c)
                cleaned_row.append(val)
                row_generalized = row_generalized or changed
            elif qk in ("EVENT_DATE", "EVENT_DATE_MDY") and gid is not None:
                val, changed = _shift_date_str(c, gid, mm_dd_first=(qk == "EVENT_DATE_MDY"), secret=secret)
                cleaned_row.append(val)
                row_generalized = row_generalized or changed
            else:
                cleaned_row.append(clean_text(c))

        exported_pid = None
        if pid is not None and id_col_idx is not None and id_col_idx < len(cleaned_row):
            cleaned_row[id_col_idx] = pid
            exported_pid = pid
        w.writerow(cleaned_row)
        rec = {"file": f"sanitized/{rel}", "loc": f"row:{i}", "patient": exported_pid}
        if row_generalized:
            rec["status"] = "generalized"
            Stats.generalized += 1
        records.append(rec)
        Stats.records += 1
        Stats.linked += exported_pid is not None
    return buf.getvalue()


_FHIR_DATE_KEYS = frozenset({
    "date", "authoredOn", "effectiveDateTime", "performedDateTime", "recordedDate", "onsetDateTime", "start", "end",
})


def _collect_fhir_refs(obj, out: list[str]) -> None:
    if isinstance(obj, dict):
        ref = obj.get("reference")
        if isinstance(ref, str) and ref.strip():
            out.append(ref.strip())
        for v in obj.values():
            _collect_fhir_refs(v, out)
    elif isinstance(obj, list):
        for item in obj:
            _collect_fhir_refs(item, out)


def _validate_fhir_bundle(bundle: dict) -> tuple[set[str], set[str]]:
    """Validate FHIR Bundle structure and internal references (urn:uuid:, Resource/id, #contained)."""
    if not isinstance(bundle, dict) or bundle.get("resourceType") != "Bundle":
        raise ValueError("invalid_fhir_bundle")
    entries = bundle.get("entry")
    if not isinstance(entries, list) or not isinstance(bundle.get("type"), str):
        raise ValueError("invalid_fhir_bundle")

    full_urls: set[str] = set()
    rel_targets: set[str] = set()
    for e in entries:
        if not isinstance(e, dict):
            raise ValueError("invalid_fhir_bundle")
        res = e.get("resource")
        if not isinstance(res, dict) or not isinstance(res.get("resourceType"), str) or not res["resourceType"]:
            raise ValueError("invalid_fhir_bundle")
        fu = e.get("fullUrl")
        if isinstance(fu, str) and fu:
            full_urls.add(fu)
        rid = res.get("id")
        if isinstance(rid, str) and rid:
            rel_targets.add(f"{res['resourceType']}/{rid}")

    for e in entries:
        res = e["resource"]
        contained_ids: set[str] = set()
        if isinstance(res.get("contained"), list):
            for c in res["contained"]:
                if isinstance(c, dict) and isinstance(c.get("id"), str) and c["id"]:
                    contained_ids.add(f"#{c['id']}")
        refs: list[str] = []
        _collect_fhir_refs(res, refs)
        for ref in refs:
            if ref.startswith(("http://", "https://")):
                continue
            if ref.startswith("#"):
                if ref not in contained_ids:
                    raise ValueError("invalid_fhir_bundle")
            elif ref.startswith("urn:uuid:"):
                if ref not in full_urls:
                    raise ValueError("invalid_fhir_bundle")
            elif "/" in ref:
                if ref not in rel_targets:
                    raise ValueError("invalid_fhir_bundle")
            else:
                raise ValueError("invalid_fhir_bundle")
    return full_urls, rel_targets


def _rewrite_fhir_refs(obj, ref_map: dict[str, str], pid: str | None) -> None:
    if isinstance(obj, dict):
        ref = obj.get("reference")
        if isinstance(ref, str) and ref in ref_map:
            obj["reference"] = ref_map[ref]
            if isinstance(obj.get("display"), str) and ref_map[ref].startswith("urn:uuid:") or ref in ref_map:
                if isinstance(obj.get("display"), str) and obj["display"].strip():
                    obj["display"] = pid or "[PATIENT_NAME]"
        for v in obj.values():
            _rewrite_fhir_refs(v, ref_map, pid)
    elif isinstance(obj, list):
        for item in obj:
            _rewrite_fhir_refs(item, ref_map, pid)


def _shift_fhir_dates(obj, gid: str, secret: bytes | None, gen_flag: list[bool]) -> None:
    if isinstance(obj, dict):
        for k, v in obj.items():
            if k in _FHIR_DATE_KEYS and isinstance(v, str) and len(v) >= 10:
                shifted, changed = _shift_date_str(v, gid, secret=secret)
                if changed:
                    obj[k] = shifted
                    gen_flag[0] = True
            elif isinstance(v, (dict, list)):
                _shift_fhir_dates(v, gid, secret, gen_flag)
    elif isinstance(obj, list):
        for item in obj:
            _shift_fhir_dates(item, gid, secret, gen_flag)


def _sanitize_fhir_div(div: str, patient_terms: list[str], pid: str | None) -> str:
    cleaned = clean_text(div)
    for term in sorted(patient_terms, key=len, reverse=True):
        if term and len(term) >= 3:
            rx = re.compile(re.escape(term), re.IGNORECASE)
            cleaned, n = rx.subn("[REDACTED]", cleaned)
            Stats.identifiers += n
    if pid and "[MRN]" in cleaned:
        cleaned = cleaned.replace("[MRN]", pid, 1)
    return cleaned


def _sanitize_fhir_patient(pat: dict, pid: str | None, patient_terms: list[str]) -> None:
    if isinstance(pat.get("name"), list):
        for nm in pat["name"]:
            if isinstance(nm, dict):
                if isinstance(nm.get("text"), str) and nm["text"].strip():
                    patient_terms.append(nm["text"].strip())
                    nm["text"] = "[PATIENT_NAME]"
                    Stats.identifiers += 1
                if isinstance(nm.get("family"), str) and nm["family"].strip():
                    patient_terms.append(nm["family"].strip())
                    nm["family"] = "[PATIENT_NAME]"
                    Stats.identifiers += 1
                if isinstance(nm.get("given"), list):
                    for idx, g in enumerate(nm["given"]):
                        if isinstance(g, str) and g.strip():
                            patient_terms.append(g.strip())
                            nm["given"][idx] = "[PATIENT_NAME]"
                            Stats.identifiers += 1

    injected_pid = False
    if isinstance(pat.get("identifier"), list):
        for ident in pat["identifier"]:
            if isinstance(ident, dict) and isinstance(ident.get("value"), str) and ident["value"].strip():
                patient_terms.append(ident["value"].strip())
                if pid and not injected_pid:
                    ident["value"] = pid
                    injected_pid = True
                else:
                    ident["value"] = "[MRN]"
                Stats.identifiers += 1
    if pid and not injected_pid:
        pat.setdefault("identifier", []).append({"system": "urn:raksha:pseudonym", "value": pid})

    if isinstance(pat.get("telecom"), list):
        for tc in pat["telecom"]:
            if isinstance(tc, dict) and isinstance(tc.get("value"), str) and tc["value"].strip():
                patient_terms.append(tc["value"].strip())
                sys_tc = str(tc.get("system", "")).lower()
                tc["value"] = "[EMAIL]" if sys_tc == "email" else "[PHONE]"
                Stats.identifiers += 1

    if isinstance(pat.get("address"), list):
        for addr in pat["address"]:
            if isinstance(addr, dict):
                if isinstance(addr.get("line"), list):
                    for idx, ln in enumerate(addr["line"]):
                        if isinstance(ln, str) and ln.strip():
                            patient_terms.append(ln.strip())
                            addr["line"][idx] = "[ADDRESS]"
                            Stats.identifiers += 1
                if isinstance(addr.get("text"), str) and addr["text"].strip():
                    patient_terms.append(addr["text"].strip())
                    addr["text"] = "[ADDRESS]"
                    Stats.identifiers += 1
                if isinstance(addr.get("postalCode"), str) and addr["postalCode"].strip():
                    patient_terms.append(addr["postalCode"].strip())
                    addr["postalCode"] = "[PIN]"
                    Stats.identifiers += 1

    if isinstance(pat.get("birthDate"), str) and pat["birthDate"].strip():
        patient_terms.append(pat["birthDate"].strip())
        del pat["birthDate"]
        Stats.identifiers += 1

    if isinstance(pat.get("contact"), list):
        for c in pat["contact"]:
            if isinstance(c, dict):
                if isinstance(c.get("name"), dict) and isinstance(c["name"].get("text"), str) and c["name"]["text"].strip():
                    patient_terms.append(c["name"]["text"].strip())
                    c["name"]["text"] = "[RELATIVE_NAME]"
                    Stats.identifiers += 1
                if isinstance(c.get("telecom"), list):
                    for tc in c["telecom"]:
                        if isinstance(tc, dict) and isinstance(tc.get("value"), str) and tc["value"].strip():
                            patient_terms.append(tc["value"].strip())
                            tc["value"] = "[PHONE]"
                            Stats.identifiers += 1


def sanitize_fhir_bundle(
    data: dict,
    *,
    pid: str | None = None,
    gid: str | None = None,
    secret: bytes | None = None,
) -> tuple[dict, bool, bool]:
    """Validate, remap references deterministically, and sanitize a FHIR R4 Bundle."""
    _validate_fhir_bundle(data)
    bundle = copy.deepcopy(data)
    entries = bundle["entry"]
    patient_count = sum(1 for e in entries if e["resource"].get("resourceType") == "Patient")
    effective_pid = pid if patient_count == 1 else None

    ref_map: dict[str, str] = {}
    for idx, e in enumerate(entries):
        res = e["resource"]
        rt = res["resourceType"]
        old_fu = e.get("fullUrl")
        old_id = res.get("id")
        seed = f"{idx}|{rt}|{old_fu or ''}|{old_id or ''}".encode("utf-8")
        new_uuid = str(uuid.UUID(bytes=hashlib.sha256(seed).digest()[:16], version=4))
        new_fu = f"urn:uuid:{new_uuid}"
        if isinstance(old_fu, str) and old_fu:
            e["fullUrl"] = new_fu
            ref_map[old_fu] = new_fu
        if isinstance(old_id, str) and old_id:
            res["id"] = new_uuid
            ref_map[f"{rt}/{old_id}"] = f"{rt}/{new_uuid}"

    patient_terms: list[str] = []
    for e in entries:
        res = e["resource"]
        if res.get("resourceType") == "Patient":
            _sanitize_fhir_patient(res, effective_pid, patient_terms)

    _rewrite_fhir_refs(bundle, ref_map, effective_pid)

    gen_flag = [False]
    for e in entries:
        res = e["resource"]
        rt = res.get("resourceType")
        if rt not in ("Practitioner", "Organization"):
            if isinstance(res.get("text"), dict) and isinstance(res["text"].get("div"), str):
                res["text"]["div"] = _sanitize_fhir_div(res["text"]["div"], patient_terms, effective_pid)
            if rt == "DocumentReference" and isinstance(res.get("content"), list):
                for item in res["content"]:
                    if isinstance(item, dict) and isinstance(item.get("attachment"), dict):
                        att = item["attachment"]
                        if isinstance(att.get("data"), str):
                            att["data"] = _sanitize_embedded_b64(att["data"], str(att.get("contentType", "")), 0)
            if gid is not None:
                _shift_fhir_dates(res, gid, secret, gen_flag)

    _validate_fhir_bundle(bundle)
    return bundle, (effective_pid is not None), gen_flag[0]


def process_json(
    text: str,
    rel: str,
    records: list,
    *,
    orig_rel: str | None = None,
    internal_groups: dict[tuple[str, str], str | None] | None = None,
    group_psns: dict[str, str] | None = None,
    secret: bytes | None = None,
) -> str:
    data = json.loads(text)
    is_fhir = isinstance(data, dict) and data.get("resourceType") == "Bundle"
    src_rel = rel if orig_rel is None else orig_rel
    if is_fhir:
        gid = internal_groups.get((src_rel, "doc")) if internal_groups else None
        pid = group_psns.get(gid) if (gid and group_psns) else None
        cleaned, linked, generalized = sanitize_fhir_bundle(data, pid=pid, gid=gid, secret=secret)
        exported_pid = pid if linked else None
        rec = {"file": f"sanitized/{rel}", "loc": "doc", "patient": exported_pid}
        if generalized:
            rec["status"] = "generalized"
            Stats.generalized += 1
        records.append(rec)
        Stats.records += 1
        Stats.linked += exported_pid is not None
        return json.dumps(cleaned, ensure_ascii=False, indent=2) + "\n"
    is_doc = not isinstance(data, dict) or not any(
        isinstance(v, list) and v and all(isinstance(x, dict) for x in v) for v in data.values()
    )
    if is_doc:  # single object: one record for the whole file
        gid = internal_groups.get((src_rel, "doc")) if internal_groups else None
        pid = group_psns.get(gid) if (gid and group_psns) else None
        gen_flag = [False]
        cleaned = clean_value(data, is_fhir=False, gid=gid, secret=secret, gen_flag=gen_flag)
        exported_pid = pid if (pid is not None and _inject_json_pid(cleaned, pid)) else None
        rec = {"file": f"sanitized/{rel}", "loc": "doc", "patient": exported_pid}
        if gen_flag[0]:
            rec["status"] = "generalized"
            Stats.generalized += 1
        records.append(rec)
        Stats.records += 1
        Stats.linked += exported_pid is not None
    else:
        cleaned = clean_value(data, is_fhir=False)
        for (orig_k, orig_v), (clean_k, clean_v) in zip(data.items(), cleaned.items()):
            if isinstance(orig_v, list) and orig_v and all(isinstance(x, dict) for x in orig_v) and isinstance(clean_v, list):
                orig_ptr = orig_k.replace("~", "~0").replace("/", "~1")
                safe_k = clean_text(orig_k)
                use_doc_loc = safe_k != orig_k or _component_has_pii(orig_k)
                pointer_key = clean_k.replace("~", "~0").replace("/", "~1")
                for i, (orig_item, _) in enumerate(zip(orig_v, clean_v)):
                    orig_loc = f"/{orig_ptr}/{i}"
                    out_loc = "doc" if use_doc_loc else f"/{pointer_key}/{i}"
                    gid = internal_groups.get((src_rel, orig_loc)) if internal_groups else None
                    pid = group_psns.get(gid) if (gid and group_psns) else None
                    gen_flag = [False]
                    clean_v[i] = clean_value(orig_item, is_fhir=False, gid=gid, secret=secret, gen_flag=gen_flag)
                    exported_pid = pid if (pid is not None and _inject_json_pid(clean_v[i], pid)) else None
                    rec = {"file": f"sanitized/{rel}", "loc": out_loc, "patient": exported_pid}
                    if gen_flag[0]:
                        rec["status"] = "generalized"
                        Stats.generalized += 1
                    records.append(rec)
                    Stats.records += 1
                    Stats.linked += exported_pid is not None
    return json.dumps(cleaned, ensure_ascii=False, indent=2) + "\n"


def process_text(
    text: str,
    rel: str,
    records: list,
    *,
    orig_rel: str | None = None,
    internal_groups: dict[tuple[str, str], str | None] | None = None,
    group_psns: dict[str, str] | None = None,
    secret: bytes | None = None,
) -> str:
    src_rel = rel if orig_rel is None else orig_rel
    gid = internal_groups.get((src_rel, "doc")) if internal_groups else None
    pid = group_psns.get(gid) if (gid and group_psns) else None
    cleaned = clean_text(text)
    gen = False
    if gid is not None:
        def _shift_match(m: re.Match) -> str:
            nonlocal gen
            shifted, changed = _shift_date_str(m.group(2), gid, secret=secret)
            if changed:
                gen = True
            return m.group(1) + shifted
        cleaned = _TEXT_EVENT_DATE_RX.sub(_shift_match, cleaned)

    exported_pid = None
    if pid is not None:
        if "[MRN]" in cleaned:
            cleaned = cleaned.replace("[MRN]", pid, 1)
        elif "[PATIENT_NAME]" in cleaned:
            cleaned = cleaned.replace("[PATIENT_NAME]", pid, 1)
        else:
            cleaned = f"Patient: {pid}\n{cleaned}"
        exported_pid = pid
    rec = {"file": f"sanitized/{rel}", "loc": "doc", "patient": exported_pid}
    if gen:
        rec["status"] = "generalized"
        Stats.generalized += 1
    records.append(rec)
    Stats.records += 1
    Stats.linked += exported_pid is not None
    return cleaned


def peak_rss_mb() -> float:
    try:
        import resource
        r = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
        return round(r / 1024 if sys.platform != "darwin" else r / 1048576, 1)
    except Exception:  # noqa: BLE001 - not available on every OS
        return 0.0


def run_pipeline(inp: Path, out: Path) -> tuple[int, dict[tuple[str, str], str | None]]:
    """Run two-pass extraction + conservative linkage + Phase 3B redaction/export."""
    t0 = time.monotonic()
    Stats.identifiers = 0
    Stats.records = 0
    Stats.linked = 0
    Stats.generalized = 0
    Stats.suppressed = 0
    san = out / "sanitized"
    san.mkdir(parents=True, exist_ok=True)
    files, records = [], []
    used_paths: set[str] = set()
    sys.setrecursionlimit(5000)

    # Pass 1: parse eligible files and extract identity evidence before redaction
    parsed_items: list[tuple[str, dict, str, str, str | None]] = []
    evidences: list[RecordEvidence] = []
    for path in sorted(p for p in inp.rglob("*") if p.is_file()):
        rel = path.relative_to(inp).as_posix()
        raw = path.read_bytes()
        entry = {"input_sha256": hashlib.sha256(raw).hexdigest()}
        ext = path.suffix.lower()
        try:
            if ext not in (".csv", ".tsv", ".json", ".txt"):
                raise ValueError("unsupported_format")
            if not raw.strip():
                raise ValueError("empty_file")
            text = decode(raw)
            if text is None:
                raise ValueError("undecodable_text")
            if "\x00" in text:
                raise ValueError("null_bytes")
            if ext in (".csv", ".tsv"):
                evidences.extend(extract_csv_evidences(text, "\t" if ext == ".tsv" else ",", rel))
            elif ext == ".json":
                evidences.extend(extract_json_evidences(text, rel))
            else:
                evidences.append(extract_txt_evidence(text, rel))
            parsed_items.append((rel, entry, ext, text, None))
        except (ValueError, RecursionError, UnicodeError, csv.Error) as exc:
            reason = "deep_json" if isinstance(exc, RecursionError) else (
                str(exc) if isinstance(exc, ValueError) and str(exc).isidentifier() else type(exc).__name__
            )
            entry.update(output=None, status="quarantined", reason=reason)
            parsed_items.append((rel, entry, ext, "", reason))

    # Pass 2: resolve internal patient groups & assign collision-free keyed pseudonyms
    secret = os.environ.get("RAKSHA_SECRET", "").encode()
    internal_groups = resolve_patient_groups(evidences)
    group_psns = assign_group_pseudonyms(internal_groups, secret=secret)

    # Pass 3: redact, inject pseudonyms, and export
    for rel, entry, ext, text, err_reason in parsed_items:
        if err_reason is None:
            try:
                out_rel = sanitize_rel_path(rel, used_paths)
                if ext in (".csv", ".tsv"):
                    result = process_csv(
                        text, "\t" if ext == ".tsv" else ",", out_rel, records,
                        orig_rel=rel, internal_groups=internal_groups, group_psns=group_psns, secret=secret,
                    )
                elif ext == ".json":
                    result = process_json(
                        text, out_rel, records,
                        orig_rel=rel, internal_groups=internal_groups, group_psns=group_psns, secret=secret,
                    )
                else:
                    result = process_text(
                        text, out_rel, records,
                        orig_rel=rel, internal_groups=internal_groups, group_psns=group_psns, secret=secret,
                    )
                dest = san / out_rel
                dest.parent.mkdir(parents=True, exist_ok=True)
                dest.write_text(result, encoding="utf-8", newline="")
                entry.update(output=f"sanitized/{out_rel}", status="sanitized")
            except (ValueError, RecursionError, UnicodeError, csv.Error) as exc:
                reason = str(exc) if isinstance(exc, ValueError) and str(exc).isidentifier() else type(exc).__name__
                entry.update(output=None, status="quarantined", reason=reason)
        files.append(entry)

    # Records whose file ended up quarantined must not be listed; verify every exported file exists
    exported = {e["output"] for e in files if e["output"] and (out / e["output"]).is_file()}
    records = [r for r in records if r["file"] in exported]

    with open(out / "records.jsonl", "w", encoding="utf-8") as f:
        for r in records:
            f.write(json.dumps(r, ensure_ascii=False, sort_keys=True) + "\n")

    n_san = sum(e["status"] == "sanitized" for e in files)
    n_quar = sum(e["status"] == "quarantined" for e in files)
    report = {
        "schema": "raksha-report/1",
        "files": files,
        "counts": {
            "files_total": len(files), "files_sanitized": n_san, "files_quarantined": n_quar,
            "records_processed": len(records), "identifiers_detected": Stats.identifiers,
            "records_linked": sum(r["patient"] is not None for r in records),
            "records_generalized": sum(r.get("status") == "generalized" for r in records),
            "records_suppressed": Stats.suppressed,
            "records_quarantined": 0,
        },
        "timing": {"seconds": round(time.monotonic() - t0, 2)},
        "resources": {"peak_rss_mb": peak_rss_mb()},
    }
    (out / "report.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    # Only counts go to stdout: stdout and stderr are scanned for PII.
    print(f"files {len(files)} sanitized {n_san} quarantined {len(files) - n_san} records {len(records)}")
    return 0, internal_groups


def main() -> int:
    ap = argparse.ArgumentParser(description="Secret Wards starter pipeline")
    ap.add_argument("--input", required=True)
    ap.add_argument("--output", required=True)
    a = ap.parse_args()
    rc, _ = run_pipeline(Path(a.input), Path(a.output))
    return rc


if __name__ == "__main__":
    sys.exit(main())
