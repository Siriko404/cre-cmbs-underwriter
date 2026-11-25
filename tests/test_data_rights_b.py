"""Data-rights gate for DAT-02 (R0 tables and CMHC raw assets)."""

import html
import json
import os
import re
import unittest
from unittest import skipUnless
import zipfile
from pathlib import Path
from tempfile import TemporaryDirectory

from crecredit import paths
from tests.evidence import write_evidence


def _r0_tables(doc):
    tables = {}
    current = None
    lines = doc.splitlines()
    i = 0
    n = len(lines)
    while i < n:
        m = re.match(r"###\s+(R0-\d+)", lines[i])
        if m:
            current = m.group(1)
            i += 1
            continue
        if current is not None and lines[i].strip().startswith("|"):
            block = []
            while i < n and lines[i].strip().startswith("|"):
                block.append(lines[i])
                i += 1
            tables[current] = block
            current = None
            continue
        i += 1
    return tables


BLANK_TOKENS = {"", "R0-1 pending", "TBD", "-"}


def _table_blank(table_lines):
    # skip header + separator
    data_rows = table_lines[2:]
    for row in data_rows:
        cells = [c.strip() for c in row.strip().strip("|").split("|")]
        if any(cell in BLANK_TOKENS for cell in cells):
            return True
    return False


def _r0_1_status(doc, tables):
    if "R0-1" in tables:
        for row in tables["R0-1"][2:]:
            cells = [c.strip() for c in row.strip().strip("|").split("|")]
            if len(cells) < 2:
                continue
            if "raw" in cells[0].lower() and ".xlsx" in cells[0].lower() and "status" in cells[0].lower():
                value = cells[1].strip()
                if value:
                    return value
    # fallback: search whole doc for a standalone status token
    for token in ("UNCONFIRMED", "FORBIDDEN", "ALLOWED"):
        if re.search(r"(?<![A-Za-z])" + token + r"(?![A-Za-z])", doc):
            # only if it appears as a value-ish token; prefer UNCONFIRMED/FORBIDDEN over ALLOWED
            pass
    upper = doc.upper()
    if "UNCONFIRMED" in upper:
        return "UNCONFIRMED"
    if "FORBIDDEN" in upper:
        return "FORBIDDEN"
    if "ALLOWED" in upper:
        return "ALLOWED"
    return ""



def _first_sheet_a1(path):
    try:
        with zipfile.ZipFile(path) as zf:
            sheet_names = sorted(
                n for n in zf.namelist()
                if re.search(r"xl/worksheets/sheet\d+\.xml", n)
            )
            if not sheet_names:
                sheet_names = [
                    n for n in zf.namelist()
                    if n.endswith(".xml") and "sheet" in n.lower()
                ]
            if not sheet_names:
                return ""
            xml = zf.read(sheet_names[0]).decode("utf-8", "ignore")
            m = re.search(r'<c r="A1"(?:\s[^>]*)?>(.*?)</c>', xml, re.S)
            if not m:
                m = re.search(r'<c r="A[1-5]"(?:\s[^>]*)?>(.*?)</c>', xml, re.S)
            if not m:
                return ""
            cell = m.group(1)
            tag = m.group(0)
            if 't="s"' in tag:
                vm = re.search(r"<v>(\d+)</v>", cell)
                if vm and "xl/sharedStrings.xml" in zf.namelist():
                    idx = int(vm.group(1))
                    ss = zf.read("xl/sharedStrings.xml").decode("utf-8", "ignore")
                    sis = re.findall(r"<si>(.*?)</si>", ss, re.S)
                    if idx < len(sis):
                        tm = re.search(r"<t[^>]*>(.*?)</t>", sis[idx], re.S)
                        if tm:
                            return html.unescape(tm.group(1)).strip()
                return ""
            tm = re.search(r"<t[^>]*>(.*?)</t>", cell, re.S)
            if tm:
                return html.unescape(tm.group(1)).strip()
            return ""
    except Exception:
        return ""


def _is_exempt(path, cache_dir, data_dir):
    parts = path.parts
    synthetic = False
    # cache/market/synthetic/
    try:
        rel = path.relative_to(cache_dir)
        if rel.parts[:2] == ("market", "synthetic") or "synthetic" in rel.parts:
            synthetic = True
    except ValueError:
        pass
    if "tests" in parts and "fixtures" in parts and "synthetic" in parts:
        synthetic = True
    if "fixtures" in parts and "synthetic" in parts:
        synthetic = True
    if not synthetic:
        return False
    return _first_sheet_a1(path) == "SYNTHETIC TEST FIXTURE - NOT CMHC DATA"


def _xlsx_files(cache_dir, data_dir):
    result = []
    for root in (cache_dir, data_dir):
        if root.exists():
            for p in root.rglob("*.xlsx"):
                result.append(p)
    return result


def audit(doc: str, cache_dir: Path, data_dir: Path) -> list[str]:
    problems = []
    tables = _r0_tables(doc)
    # blank cells in any R0 table
    for r0 in ("R0-1", "R0-2", "R0-3", "R0-4"):
        if r0 in tables and _table_blank(tables[r0]):
            problems.append(f"{r0} table has blank cells")
    # cmhc_cities non-empty while R0-1 blank
    r0_1_blank = ("R0-1" in tables) and _table_blank(tables["R0-1"])
    cities_path = data_dir / "cmhc_cities.json"
    if r0_1_blank and cities_path.exists():
        try:
            payload = json.loads(cities_path.read_text(encoding="utf-8"))
        except Exception:
            payload = {}
        cities = payload.get("cities", []) if isinstance(payload, dict) else []
        if cities:
            problems.append("cmhc_cities.json is non-empty while R0-1 is blank")
    # raw xlsx
    status = _r0_1_status(doc, tables)
    allowed = (status == "ALLOWED")
    if not allowed:
        for p in _xlsx_files(cache_dir, data_dir):
            if _is_exempt(p, cache_dir, data_dir):
                continue
            problems.append(
                f"raw CMHC .xlsx present while R0-1 is {status or 'UNCONFIRMED'}: {p}"
            )
    return problems


# ---------- tests ----------

def _filled_doc():
    return """# DATA RIGHTS

### R0-1: CMHC Licence Terms
| Field | To fill in R0 |
|---|---|
| CMHC licence page URL | https://example.com |
| Date fetched (UTC) | 2026-01-01T00:00:00Z |
| Verbatim reuse/redistribution clause | clause text |
| Raw `.xlsx` in `cache/` status (`ALLOWED` / `FORBIDDEN`) | ALLOWED |
| Covered CMHC cities | Ottawa |

### R0-2: US Supervisory LTV Ceiling
| Field | To fill in R0 |
|---|---|
| Primary eCFR URL | https://example.com |
| Date fetched (UTC) | 2026-01-01T00:00:00Z |
| Verbatim improved-property LTV ceiling quote | quote |
| Confirmed ceiling value (%) | 85 |

### R0-3: Form ABS-EE
| Field | To fill in R0 |
|---|---|
| SEC Form ABS-EE URL | https://example.com |
| Date fetched (UTC) | 2026-01-01T00:00:00Z |
| Verbatim effective-date quote | quote |
| SEC ABS XML Technical Specification URL, version, and ZIP SHA-256 | url |
| Verification status | verified |

### R0-4: Cross-OS Agent Skill Folder Paths
| Agent | OS | Verified user skill path | Verified project skill path | Date checked |
|---|---|---|---|---|
| Claude Code | Linux | /a | /b | 2026-01-01 |
"""


def _blank_r0_1_doc():
    doc = _filled_doc()
    # blank the status cell
    doc = doc.replace("| Raw `.xlsx` in `cache/` status (`ALLOWED` / `FORBIDDEN`) | ALLOWED |",
                      "| Raw `.xlsx` in `cache/` status (`ALLOWED` / `FORBIDDEN`) |  |")
    return doc


class DataRightsBTests(unittest.TestCase):
    def test_filled_doc_passes(self):
        with TemporaryDirectory() as tmp:
            cache = Path(tmp) / "cache"
            data = Path(tmp) / "data"
            cache.mkdir()
            data.mkdir()
            self.assertEqual(audit(_filled_doc(), cache, data), [])

    def test_blank_r0_1(self):
        with TemporaryDirectory() as tmp:
            cache = Path(tmp) / "cache"
            data = Path(tmp) / "data"
            cache.mkdir()
            data.mkdir()
            problems = audit(_blank_r0_1_doc(), cache, data)
            self.assertIn("R0-1 table has blank cells", problems)

    def test_xlsx_while_unconfirmed(self):
        with TemporaryDirectory() as tmp:
            cache = Path(tmp) / "cache"
            data = Path(tmp) / "data"
            (cache / "market" / "ottawa").mkdir(parents=True)
            (cache / "market" / "ottawa" / "cmhc.xlsx").write_bytes(b"PK\x03\x04dummy")
            data.mkdir()
            # UNCONFIRMED status doc (filled cells but unconfirmed)
            doc = _filled_doc().replace(
                "| Raw `.xlsx` in `cache/` status (`ALLOWED` / `FORBIDDEN`) | ALLOWED |",
                "| Raw `.xlsx` in `cache/` status (`ALLOWED` / `FORBIDDEN`) | UNCONFIRMED |",
            )
            problems = audit(doc, cache, data)
            self.assertEqual(
                problems,
                [
                    "raw CMHC .xlsx present while R0-1 is UNCONFIRMED: "
                    + str(cache / "market" / "ottawa" / "cmhc.xlsx")
                ],
            )

    def test_synthetic_allowed(self):
        with TemporaryDirectory() as tmp:
            cache = Path(tmp) / "cache"
            data = Path(tmp) / "data"
            (cache / "market" / "synthetic").mkdir(parents=True)
            with zipfile.ZipFile(cache / "market" / "synthetic" / "cmhc.xlsx", "w") as zf:
                zf.writestr(
                    "xl/worksheets/sheet1.xml",
                    '<?xml version="1.0" encoding="UTF-8"?>'
                    '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
                    '<sheetData><row r="1"><c r="A1" t="inlineStr"><is><t>'
                    "SYNTHETIC TEST FIXTURE - NOT CMHC DATA"
                    "</t></is></c></row></sheetData></worksheet>",
                )
            data.mkdir()
            doc = _filled_doc().replace("ALLOWED", "UNCONFIRMED")
            problems = audit(doc, cache, data)
            self.assertEqual(problems, [])

    @skipUnless(os.environ.get("CRE_CREDIT_GATE") == "1", "acceptance gate")
    def test_repo_doc_gate(self):
        root = Path(__file__).resolve().parents[1]
        doc = (root / "docs" / "DATA-RIGHTS-B.md").read_text(encoding="utf-8")
        problems = audit(doc, root / "cache", root / "data")
        tables = _r0_tables(doc)
        tables_filled = sum(
            1 for r0 in ("R0-1", "R0-2", "R0-3", "R0-4")
            if r0 in tables and not _table_blank(tables[r0])
        )
        unconfirmed_shipped = sum(
            1 for pr in problems if "raw CMHC .xlsx" in pr
        )
        write_evidence(
            "dat02_rights_gate",
            {
                "tables_filled": tables_filled,
                "unconfirmed_shipped": unconfirmed_shipped,
                "pass": problems == [],
            },
        )
        self.assertEqual(problems, [], problems)


    def test_confirmed_l1_tables_recorded(self):
        root = Path(__file__).resolve().parents[1]
        doc = (root / "docs" / "DATA-RIGHTS-B.md").read_text(encoding="utf-8")
        tables = _r0_tables(doc)
        self.assertFalse(_table_blank(tables["R0-2"]), "R0-2 should be completely filled")
        self.assertFalse(_table_blank(tables["R0-4"]), "R0-4 should be completely filled")
        self.assertIn("| Confirmed ceiling value (%) | 85 |", doc)
        problems = audit(doc, root / "cache", root / "data")
        self.assertFalse(any("raw CMHC .xlsx" in pr for pr in problems), problems)


if __name__ == "__main__":
    unittest.main()
