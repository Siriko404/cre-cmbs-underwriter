"""Offline cache contract: hashes, snapshot, synthetic market, no raw CMHC data."""

from __future__ import annotations

import hashlib
import json
import re
import subprocess
import sys
import unittest
import zipfile
from pathlib import Path
from tempfile import TemporaryDirectory

from tests.helpers import repo_root

ROOT = repo_root()
CACHE = ROOT / "cache"
INDEX_PATH = CACHE / "index.json"
TOOL = ROOT / "tools" / "build_cache.py"
FILING_DATES = ["2026-08-11", "2026-09-11", "2026-10-13"]
PROPERTY_NAMES = [
    "usd_office",
    "cad_multifamily_ottawa",
    "cad_industrial_ottawa",
]


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _index():
    return json.loads(INDEX_PATH.read_text(encoding="utf-8"))


def _resolve(relative: str) -> Path:
    direct = CACHE / relative
    if direct.is_file():
        return direct
    return ROOT / relative


def _r0_1_allows_xlsx():
    doc = (ROOT / "docs" / "DATA-RIGHTS-B.md").read_text(encoding="utf-8")
    for line in doc.splitlines():
        if line.strip().startswith("| Raw `.xlsx` in `cache/` status"):
            cells = [cell.strip() for cell in line.strip().strip("|").split("|")]
            return len(cells) > 1 and cells[1].upper() == "ALLOWED"
    return False


class CacheTests(unittest.TestCase):
    def test_cache_index_hashes(self):
        index = _index()
        hashes = index.get("sha256", {})
        self.assertTrue(hashes, "index.json must list sha256 hashes")
        for relative, expected in sorted(hashes.items()):
            with self.subTest(path=relative):
                path = _resolve(relative)
                self.assertTrue(path.is_file(), "missing cached file: " + relative)
                self.assertEqual(_sha256(path), str(expected))

    def test_synthetic_city_entry(self):
        index = _index()
        entry = index["markets"]["synthetic-city"]
        self.assertEqual(entry["name"], "Synthetic City")
        self.assertEqual(entry["workbook"], "cache/market/synthetic/cmhc_sample.xlsx")
        self.assertIs(entry["synthetic"], True)
        workbook = _resolve(entry["workbook"])
        self.assertTrue(workbook.is_file())
        self.assertEqual(index["sha256"][entry["workbook"]], _sha256(workbook))
        with zipfile.ZipFile(workbook) as archive:
            text = " ".join(
                archive.read(name).decode("utf-8", "replace")
                for name in archive.namelist()
                if name.endswith(".xml")
            )
        self.assertIn("SYNTHETIC TEST FIXTURE - NOT CMHC DATA", text)

    def test_cache_three_filings(self):
        index = _index()
        aliases = json.loads(
            (ROOT / "data" / "trust_aliases.json").read_text(encoding="utf-8")
        )
        cik = str(int(aliases["CGCMT-2022-GC48"]["cik"]))
        trust = index["trusts"][cik]
        dates = sorted(item["filing_date"] for item in trust["filings"])
        self.assertEqual(dates, FILING_DATES)
        self.assertEqual(len(trust["filings"]), 3)
        for item in trust["filings"]:
            with self.subTest(filing=item["accession"]):
                self.assertIn(item["file"], index["sha256"])
                self.assertTrue(_resolve(item["file"]).is_file())
        self.assertRegex(trust["prospectus_filing_date"], r"^\d{4}-\d{2}-\d{2}$")
        self.assertIn(trust["prospectus"], index["sha256"])
        self.assertTrue(_resolve(trust["prospectus"]).is_file())
        self.assertIn(trust["prospectus_lines"], index["sha256"])
        self.assertTrue(_resolve(trust["prospectus_lines"]).is_file())

    def test_cache_filings_are_sec_sourced(self):
        index = _index()
        aliases = json.loads(
            (ROOT / "data" / "trust_aliases.json").read_text(encoding="utf-8")
        )
        cik = str(int(aliases["CGCMT-2022-GC48"]["cik"]))
        trust = index["trusts"][cik]
        self.assertEqual(trust["name"], "Citigroup Commercial Mortgage Trust 2022-GC48")
        by_period = {item["filing_date"]: item for item in trust["filings"]}
        self.assertEqual(
            [by_period[date]["sec_filing_date"] for date in FILING_DATES],
            ["2026-08-26", "2026-09-28", "2026-10-26"],
        )
        for date_value in FILING_DATES:
            with self.subTest(period_end=date_value):
                item = by_period[date_value]
                self.assertRegex(item["accession"], r"^\d{10}-\d{2}-\d{6}$")
                text = _resolve(item["file"]).read_text(encoding="utf-8")
                period = re.search(
                    r"<reportingPeriodEndDate>\s*([^<\s]+)\s*</reportingPeriodEndDate>",
                    text, re.IGNORECASE,
                )
                self.assertIsNotNone(period)
                year, month, day = date_value.split("-")
                self.assertEqual(period.group(1), "{0}-{1}-{2}".format(month, day, year))
                self.assertIn("<assetNumber>", text)

    def test_no_real_cmhc_in_cache(self):
        if _r0_1_allows_xlsx():
            self.skipTest("R0-1 marks raw CMHC .xlsx ALLOWED")
        workbooks = sorted(CACHE.rglob("*.xlsx"))
        self.assertTrue(workbooks)
        for workbook in workbooks:
            with self.subTest(path=str(workbook)):
                relative = workbook.relative_to(CACHE).as_posix()
                self.assertTrue(
                    relative.startswith("market/synthetic/"),
                    "raw CMHC workbook outside market/synthetic/: " + relative,
                )

    def test_property_copies(self):
        index = _index()
        for name in PROPERTY_NAMES:
            with self.subTest(name=name):
                relative = index["properties"][name]
                self.assertEqual(relative, "cache/property/" + name + ".json")
                path = _resolve(relative)
                self.assertTrue(path.is_file())
                payload = json.loads(path.read_text(encoding="utf-8"))
                answers = payload.get("answers", payload)
                self.assertEqual(len(answers), 18)

    def test_add_rows_offline(self):
        with TemporaryDirectory() as tmp:
            base = Path(tmp)
            cache = base / "cache"
            sec = cache / "sec" / "1234567"
            sec.mkdir(parents=True)
            original = sec / "filing.xml"
            original.write_bytes(b"<assets/>")
            index = {
                "cache_date": "2026-10-13",
                "trusts": {"1234567": {
                    "name": "Test Trust",
                    "filings": [{
                        "accession": "0001234567-26-000001",
                        "filing_date": "2026-10-13",
                        "file": "sec/1234567/filing.xml",
                    }],
                    "prospectus": None,
                    "prospectus_filing_date": None,
                    "rows": {},
                }},
                "properties": {},
                "markets": {},
                "sha256": {"sec/1234567/filing.xml": _sha256(original)},
            }
            (cache / "index.json").write_text(
                json.dumps(index, indent=2) + "\n", encoding="utf-8"
            )
            archive = base / "archive"
            archive.mkdir()
            (archive / "request.json").write_text(
                json.dumps({"cik": "1234567", "asset": "6"}), encoding="utf-8"
            )
            kept_row = {
                "id": "L6_appraised_value", "field": "appraised_value",
                "passage_id": "P1", "file": "sources/prospectus/lines.txt",
                "lines_ref": 4, "quote": "Appraised value 1,000", "printed": "1,000",
                "scale": 1000, "value": 1000000, "column": None,
            }
            (archive / "rows.json").write_text(json.dumps({
                "mode": "loan", "asset": "6", "rows": [kept_row, {
                    "id": "L6_rejected", "field": "sponsor",
                }],
            }), encoding="utf-8")
            (archive / "checked.json").write_text(json.dumps({
                "round": 1, "kept": ["L6_appraised_value"], "set_aside": [],
            }), encoding="utf-8")

            result = subprocess.run(
                [sys.executable, str(TOOL), "--add-rows", str(archive),
                 "--cache-dir", str(cache)],
                cwd=str(ROOT), capture_output=True, text=True,
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            updated = json.loads((cache / "index.json").read_text(encoding="utf-8"))
            rows_path = updated["trusts"]["1234567"]["rows"]["6"]
            rows_file = cache / rows_path
            self.assertTrue(rows_file.is_file())
            rows = json.loads(rows_file.read_text(encoding="utf-8"))
            self.assertEqual([row["id"] for row in rows["rows"]], ["L6_appraised_value"])
            self.assertEqual(updated["sha256"][rows_path], _sha256(rows_file))
            self.assertEqual(
                updated["sha256"]["sec/1234567/filing.xml"],
                index["sha256"]["sec/1234567/filing.xml"],
            )


if __name__ == "__main__":
    unittest.main()
