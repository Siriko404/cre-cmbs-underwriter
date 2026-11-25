"""MKT-01 e2e: CMHC workbook fidelity and multifamily-only scope."""

from __future__ import annotations

import json
import os
import shutil
import tempfile
import unittest
from pathlib import Path

from crecredit import cite, cmhc, rows

from tests.e2e_cache import (
    INT01_CASES,
    REPO,
    make_cache,
    read_csv,
    run_pipeline,
    sha256,
)
from tests.evidence import write_evidence

REAL_GATE = os.environ.get("CRE_CREDIT_GATE") == "1"


def _add_ottawa(cache: Path, workbook: Path) -> None:
    index_path = cache / "index.json"
    index = json.loads(index_path.read_text(encoding="utf-8"))
    copied = cache / "markets" / "ottawa.xlsx"
    copied.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(workbook, copied)
    index.setdefault("markets", {})["ottawa"] = {
        "name": "Ottawa",
        "workbook": "markets/ottawa.xlsx",
        "country": "Canada",
    }
    index.setdefault("sha256", {})["markets/ottawa.xlsx"] = sha256(copied)
    index_path.write_text(
        json.dumps(index, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )


def _answers(cache: Path, case: str, tmp: Path, name: str, **changes) -> Path:
    source = cache / "properties" / "int01" / (case + ".json")
    payload = json.loads(source.read_text(encoding="utf-8"))
    answers = payload.get("answers", payload)
    answers.update(changes)
    target = tmp / (name + ".json")
    target.write_text(
        json.dumps(payload, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )
    return target


class MarketModeTests(unittest.TestCase):
    flags: dict[str, bool] = {}

    @classmethod
    def tearDownClass(cls) -> None:
        write_evidence("mkt01_cmhc_market", {
            "cases": sorted(cls.flags),
            "cases_checked": len(cls.flags),
            "all_pass": bool(cls.flags) and all(cls.flags.values()),
            "real_ottawa": bool(cls.flags.get("ottawa_real", False)),
        })

    def _assert_workbook_cells(self, run: Path, workbook: Path) -> list[dict]:
        copied = sorted((run / "sources" / "cmhc").glob("*.xlsx"))
        self.assertEqual(len(copied), 1)
        self.assertEqual(copied[0].read_bytes(), workbook.read_bytes())
        cells = cmhc.cells(copied[0], run)
        data_rows = read_csv(run / "data.csv")
        by_id = {row["id"]: row for row in data_rows if row["class"] == "market"}
        self.assertEqual(set(by_id), {cell["id"] for cell in cells})
        for cell in cells:
            with self.subTest(cell=cell["id"]):
                self.assertEqual(cite.check_cell(cell, run), (True, ""))
                row = by_id[cell["id"]]
                self.assertEqual(row["quote"], cell["printed"])
                self.assertEqual(row["source"], cell["file"])
                if cell["suppressed"]:
                    self.assertEqual(row["value"], "")
                    self.assertIn("suppressed:**", row["locator"])
                else:
                    self.assertEqual(row["value"], rows.fmt_decimal(cell["value"]))
                    self.assertIn("rel:" + str(cell["reliability"]), row["locator"])
        self.assertTrue(cells)
        return cells

    def test_synthetic_city_market_cells(self):
        with tempfile.TemporaryDirectory() as raw:
            tmp = Path(raw)
            cache = make_cache(tmp / "cache")
            workbook = cache / "markets" / "synthetic-city.xlsx"
            run = run_pipeline(
                REPO, cache, "market", city="Synthetic City",
                workdir=tmp / "market",
            )
            cells = self._assert_workbook_cells(run, workbook)
            self.assertEqual(len(cells), 100)
            self.assertTrue(
                any(cell["suppressed"] for cell in cells)
            )
            self.assertEqual(read_csv(run / "calcs.csv"), [])
            page = (run / "handoff.md").read_text(encoding="utf-8")
            self.assertIn("SYNTHETIC TEST FIXTURE - NOT CMHC DATA", page)
            type(self).flags["synthetic_market"] = True

    def test_property_multifamily_gets_cells_office_does_not(self):
        with tempfile.TemporaryDirectory() as raw:
            tmp = Path(raw)
            cache = make_cache(tmp / "cache")
            workbook = cache / "markets" / "synthetic-city.xlsx"
            multifamily = _answers(
                cache, INT01_CASES[1], tmp, "multifamily", city="Synthetic City"
            )
            office = _answers(
                cache, INT01_CASES[0], tmp, "office",
                city="Synthetic City", country="Canada", currency="CAD",
                property_type="office",
            )
            multi_run = run_pipeline(
                REPO, cache, "property", answers=multifamily,
                workdir=tmp / "multi",
            )
            cells = self._assert_workbook_cells(multi_run, workbook)
            self.assertEqual(len(cells), 100)
            office_run = run_pipeline(
                REPO, cache, "property", answers=office,
                workdir=tmp / "office",
            )
            market_rows = [
                row for row in read_csv(office_run / "data.csv")
                if row["class"] == "market"
            ]
            self.assertEqual(market_rows, [])
            page = (office_run / "handoff.md").read_text(encoding="utf-8")
            self.assertIn("no market data attached for office.", page)
            type(self).flags["synthetic_property_scope"] = True

    @unittest.skipUnless(REAL_GATE, "acceptance gate only")
    def test_market_ottawa_real(self):
        workbook_value = os.environ.get("CRE_CREDIT_CMHC_WORKBOOK")
        if not workbook_value:
            self.fail("CRE_CREDIT_CMHC_WORKBOOK not set for the gate run")
        workbook = Path(workbook_value)
        self.assertTrue(workbook.is_file(), str(workbook))
        with tempfile.TemporaryDirectory() as raw:
            tmp = Path(raw)
            cache = make_cache(tmp / "cache")
            _add_ottawa(cache, workbook)
            market_run = run_pipeline(
                REPO, cache, "market", city="Ottawa", workbook=workbook,
                workdir=tmp / "market",
            )
            cells = self._assert_workbook_cells(market_run, workbook)
            self.assertTrue(cells)
            page = (market_run / "handoff.md").read_text(encoding="utf-8")
            self.assertNotIn("SYNTHETIC TEST FIXTURE - NOT CMHC DATA", page)

            multifamily = _answers(cache, INT01_CASES[1], tmp, "ottawa_multi")
            office = _answers(
                cache, INT01_CASES[1], tmp, "ottawa_office",
                property_type="office",
            )
            multi_run = run_pipeline(
                REPO, cache, "property", answers=multifamily, workbook=workbook,
                workdir=tmp / "multi",
            )
            self._assert_workbook_cells(multi_run, workbook)
            office_run = run_pipeline(
                REPO, cache, "property", answers=office, workbook=workbook,
                workdir=tmp / "office",
            )
            market_rows = [
                row for row in read_csv(office_run / "data.csv")
                if row["class"] == "market"
            ]
            self.assertEqual(market_rows, [])
            self.assertIn(
                "no market data attached for office.",
                (office_run / "handoff.md").read_text(encoding="utf-8"),
            )
            type(self).flags["ottawa_real"] = True


if __name__ == "__main__":
    unittest.main()
