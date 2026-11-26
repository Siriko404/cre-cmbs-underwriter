"""B1: monthly DSCR rows follow spec 5.1 and drive per-month F1/F2 flags."""

from __future__ import annotations

import csv
import hashlib
import json
import os
import subprocess
import sys
import tempfile
import unittest
from decimal import Decimal as D
from pathlib import Path

from tests.fixtures.synthetic.make_synthetic_loan import (
    MINI_PROSP,
    REPO,
    base_loan_fields,
    base_prop_fields,
    make_xml_str,
)

TOL = D("1e-9")


def _build_3month_cache(
    root: Path,
    cik: str,
    trust_name: str,
    asset_number: str,
    months_spec: list[tuple[str, str, str, dict, list[dict]]],
) -> Path:
    """Build a synthetic 3-month cache where each month has its own loan/property fields."""
    cdir = root / "cache"
    tdir = cdir / "trusts" / cik
    tdir.mkdir(parents=True, exist_ok=True)
    filings = []
    hashes = {}
    for acc, fdate, rdate, lf, props in months_spec:
        rel = f"trusts/{cik}/{acc}.xml"
        xml_bytes = make_xml_str(asset_number, rdate, lf, props).encode("utf-8")
        (cdir / rel).write_bytes(xml_bytes)
        hashes[rel] = hashlib.sha256(xml_bytes).hexdigest()
        filings.append({"accession": acc, "filing_date": fdate, "file": rel})
    prosp_rel = f"trusts/{cik}/prospectus.html"
    prosp_bytes = MINI_PROSP.read_bytes()
    (cdir / prosp_rel).write_bytes(prosp_bytes)
    hashes[prosp_rel] = hashlib.sha256(prosp_bytes).hexdigest()
    index = {
        "cache_date": "2026-11-01",
        "trusts": {
            cik: {
                "name": trust_name,
                "filings": filings,
                "prospectus": prosp_rel,
                "prospectus_filing_date": "2026-10-20",
                "rows": {},
            }
        },
        "properties": {},
        "markets": {},
        "sha256": hashes,
    }
    (cdir / "index.json").write_text(json.dumps(index, indent=2), encoding="utf-8")
    return cdir


def _run_loan(root: Path, cdir: Path, cik: str, asset_number: str) -> dict[str, dict]:
    wdir = root / "workdir"
    wdir.mkdir(parents=True, exist_ok=True)
    env = dict(os.environ)
    env["CRE_CREDIT_CACHE"] = str(cdir)
    env["CRE_CREDIT_WORKDIR"] = str(wdir)
    for cmd in (
        ["tools/fetch.py", "loan", cik, asset_number, "--offline"],
    ):
        proc = subprocess.run(
            [sys.executable, *cmd], cwd=REPO, env=env,
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
        )
        assert proc.returncode == 0, f"{cmd} failed: {proc.stderr}"
    (wdir / "run" / "rows.json").write_text(
        json.dumps({"mode": "loan", "asset": asset_number, "rows": []}),
        encoding="utf-8",
    )
    for cmd in (["tools/check.py"], ["tools/finish.py"]):
        proc = subprocess.run(
            [sys.executable, *cmd], cwd=REPO, env=env,
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
        )
        assert proc.returncode == 0, f"{cmd} failed: {proc.stderr}"
    with (wdir / "run" / "calcs.csv").open(newline="", encoding="utf-8") as fh:
        return {row["id"]: row for row in csv.DictReader(fh)}


class MonthlyDscrTests(unittest.TestCase):
    def assertClose(self, actual_str: str, expected: D, msg: str = "") -> None:
        self.assertNotEqual(actual_str, "", msg)
        actual = D(actual_str)
        self.assertLessEqual(
            abs(actual - expected),
            max(TOL, TOL * abs(expected)),
            f"{msg}: got {actual}, expected {expected}",
        )

    def test_monthly_dscr_annual_period_and_part_year_with_annual_ds(self):
        """Three months: 12-mo annual, 6-mo period NOI + period DS, 6-mo period NOI + annual DS."""
        lf = base_loan_fields(
            totalScheduledPrincipalInterestDueAmount="41666.67",
            periodicPrincipalAndInterestPaymentSecuritizationAmount="41666.67",
        )
        # M202608: 12-month annual NOI=600,000, annual DS=500,000 -> DSCR = 1.20x; UW DSCR = 1.70x -> F2 raised, F1 not raised
        p_aug = base_prop_fields(
            mostRecentDebtServiceCoverageCode="F",
            mostRecentNetOperatingIncomeAmount="600000",
            mostRecentDebtServiceAmount="500000",
            netOperatingIncomeSecuritizationAmount="850000",
            debtServiceCoverageNetOperatingIncomeSecuritizationPercentage="1.70",
            mostRecentFinancialsStartDate="2025-07-01",
            mostRecentFinancialsEndDate="2026-06-30",
        )
        # M202609: 6-month period NOI=225,000, 6-month period DS=250,000 -> DSCR = 0.90x -> F1 raised, F2 raised
        p_sep = base_prop_fields(
            mostRecentDebtServiceCoverageCode="F",
            mostRecentNetOperatingIncomeAmount="225000",
            mostRecentDebtServiceAmount="250000",
            netOperatingIncomeSecuritizationAmount="850000",
            debtServiceCoverageNetOperatingIncomeSecuritizationPercentage="1.70",
            mostRecentFinancialsStartDate="2026-01-01",
            mostRecentFinancialsEndDate="2026-06-30",
        )
        # M202610 (latest): 6-month period NOI=425,000 (~0.5*850k), annual DS=500,000 -> ds_period=250,000, DSCR=1.70x -> F1/F2 not raised
        p_oct = base_prop_fields(
            mostRecentDebtServiceCoverageCode="F",
            mostRecentNetOperatingIncomeAmount="425000",
            mostRecentDebtServiceAmount="500000",
            netOperatingIncomeSecuritizationAmount="850000",
            debtServiceCoverageNetOperatingIncomeSecuritizationPercentage="1.70",
            mostRecentFinancialsStartDate="2026-01-01",
            mostRecentFinancialsEndDate="2026-06-30",
        )
        months_spec = [
            ("0008880101-26-000003", "2026-10-13", "2026-10-31", lf, [p_oct]),
            ("0008880101-26-000002", "2026-09-13", "2026-09-30", lf, [p_sep]),
            ("0008880101-26-000001", "2026-08-13", "2026-08-31", lf, [p_aug]),
        ]
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            cdir = _build_3month_cache(root, "8880101", "Synthetic Trust B1-1", "10", months_spec)
            calcs = _run_loan(root, cdir, "8880101", "10")

            # August (annual): 600000 / 500000 = 1.2
            self.assertClose(calcs["L10_dscr_M202608"]["value"], D("1.2"), "Aug DSCR")
            self.assertEqual(calcs["L10_dscr_M202608"]["unit"], "x")
            self.assertEqual(calcs["L10_F1_M202608"]["note"], "not raised")
            self.assertEqual(calcs["L10_F2_M202608"]["note"], "raised")

            # September (6-mo period NOI & period DS): 225000 / 250000 = 0.9
            self.assertClose(calcs["L10_dscr_M202609"]["value"], D("0.9"), "Sep DSCR")
            self.assertNotIn("L10_ds_period_M202609", calcs)
            self.assertEqual(calcs["L10_F1_M202609"]["note"], "raised")
            self.assertEqual(calcs["L10_F2_M202609"]["note"], "raised")

            # October (latest, 6-mo period NOI & annual DS): ds_period = 500000*6/12 = 250000, DSCR = 425000/250000 = 1.7
            self.assertClose(calcs["L10_ds_period"]["value"], D("250000"), "Oct ds_period")
            self.assertClose(calcs["L10_dscr"]["value"], D("1.7"), "Oct DSCR")
            self.assertEqual(calcs["L10_F1_M202610"]["note"], "not raised")
            self.assertEqual(calcs["L10_F2_M202610"]["note"], "not raised")

    def test_earlier_month_3mo_and_9mo_part_year_with_annual_ds(self):
        """Part-year periods (3-month and 9-month) in earlier months apply spec 5.1 line 225."""
        lf = base_loan_fields(totalScheduledPrincipalInterestDueAmount="41666.67")
        # M202608: 3-month NOI=212,500 (0.25*850k), annual DS=500,000 -> ds_period=125,000, DSCR=1.70x
        p_aug = base_prop_fields(
            mostRecentNetOperatingIncomeAmount="212500",
            mostRecentDebtServiceAmount="500000",
            netOperatingIncomeSecuritizationAmount="850000",
            debtServiceCoverageNetOperatingIncomeSecuritizationPercentage="1.70",
            mostRecentFinancialsStartDate="2026-01-01",
            mostRecentFinancialsEndDate="2026-03-31",
        )
        # M202609: 9-month NOI=300,000 (~0.35*850k -> wait: 0.75*850k=637500; use 562500/850k=0.6617, |r-0.75|=0.088<=0.15, |r-1|=0.338>0.25)
        # ds_period = 500000 * 9 / 12 = 375000 -> DSCR = 562500 / 375000 = 1.50x
        p_sep = base_prop_fields(
            mostRecentNetOperatingIncomeAmount="562500",
            mostRecentDebtServiceAmount="500000",
            netOperatingIncomeSecuritizationAmount="850000",
            debtServiceCoverageNetOperatingIncomeSecuritizationPercentage="2.00",
            mostRecentFinancialsStartDate="2026-01-01",
            mostRecentFinancialsEndDate="2026-09-30",
        )
        # M202610: annual NOI=900,000, DS=500,000 -> DSCR=1.80x
        p_oct = base_prop_fields(
            mostRecentNetOperatingIncomeAmount="900000",
            mostRecentDebtServiceAmount="500000",
            netOperatingIncomeSecuritizationAmount="850000",
            debtServiceCoverageNetOperatingIncomeSecuritizationPercentage="1.70",
        )
        months_spec = [
            ("0008880102-26-000003", "2026-10-13", "2026-10-31", lf, [p_oct]),
            ("0008880102-26-000002", "2026-09-13", "2026-09-30", lf, [p_sep]),
            ("0008880102-26-000001", "2026-08-13", "2026-08-31", lf, [p_aug]),
        ]
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            cdir = _build_3month_cache(root, "8880102", "Synthetic Trust B1-2", "11", months_spec)
            calcs = _run_loan(root, cdir, "8880102", "11")

            self.assertClose(calcs["L11_ds_period_M202608"]["value"], D("125000"), "3-mo ds_period")
            self.assertClose(calcs["L11_dscr_M202608"]["value"], D("1.7"), "3-mo DSCR")
            self.assertEqual(calcs["L11_F2_M202608"]["note"], "not raised")

            self.assertClose(calcs["L11_ds_period_M202609"]["value"], D("375000"), "9-mo ds_period")
            self.assertClose(calcs["L11_dscr_M202609"]["value"], D("1.5"), "9-mo DSCR")
            # 1.50 < 2.00 * 0.80 = 1.60 -> F2 raised in Sep
            self.assertEqual(calcs["L11_F2_M202609"]["note"], "raised")

            self.assertClose(calcs["L11_dscr"]["value"], D("1.8"), "Oct annual DSCR")
            self.assertEqual(calcs["L11_F2_M202610"]["note"], "not raised")

    def test_dscr_codes_c_f_and_not_computed_on_part_year_period(self):
        """DSCR codes C and F compute DSCR; not-computed codes (P, A, W, N) stay not computed even on 6-mo period + annual DS."""
        lf = base_loan_fields(totalScheduledPrincipalInterestDueAmount="41666.67")
        # 2-property loan:
        # M202608: code C (Consolidated) on P0 (P1 has no NOI/DS) -> uses P0
        p_c0 = base_prop_fields(
            1, mostRecentDebtServiceCoverageCode="C",
            mostRecentNetOperatingIncomeAmount="900000",
            mostRecentDebtServiceAmount="500000",
            netOperatingIncomeSecuritizationAmount="425000",
        )
        p_c1 = base_prop_fields(
            2, mostRecentDebtServiceCoverageCode="C",
            mostRecentNetOperatingIncomeAmount=None,
            mostRecentDebtServiceAmount=None,
            netOperatingIncomeSecuritizationAmount="425000",
        )
        # M202609: code F (Full) across both properties -> summed (450k+450k)/(250k+250k) = 1.80x
        p_f0 = base_prop_fields(
            1, mostRecentDebtServiceCoverageCode="F",
            mostRecentNetOperatingIncomeAmount="450000",
            mostRecentDebtServiceAmount="250000",
            netOperatingIncomeSecuritizationAmount="425000",
        )
        p_f1 = base_prop_fields(
            2, mostRecentDebtServiceCoverageCode="F",
            mostRecentNetOperatingIncomeAmount="450000",
            mostRecentDebtServiceAmount="250000",
            netOperatingIncomeSecuritizationAmount="425000",
        )
        # M202610 (latest): code P (Partial) with 6-month period NOI (212500 each = 425k = 0.5*850k) and annual DS (250k each = 500k)
        # Spec 5.1 line 216: Partial -> MUST stay not computed (Partial), NEVER overwritten by annualization()!
        p_p0 = base_prop_fields(
            1, mostRecentDebtServiceCoverageCode="P",
            mostRecentNetOperatingIncomeAmount="212500",
            mostRecentDebtServiceAmount="250000",
            netOperatingIncomeSecuritizationAmount="425000",
            mostRecentFinancialsStartDate="2026-01-01",
            mostRecentFinancialsEndDate="2026-06-30",
        )
        p_p1 = base_prop_fields(
            2, mostRecentDebtServiceCoverageCode="P",
            mostRecentNetOperatingIncomeAmount="212500",
            mostRecentDebtServiceAmount="250000",
            netOperatingIncomeSecuritizationAmount="425000",
            mostRecentFinancialsStartDate="2026-01-01",
            mostRecentFinancialsEndDate="2026-06-30",
        )
        months_spec = [
            ("0008880103-26-000003", "2026-10-13", "2026-10-31", lf, [p_p0, p_p1]),
            ("0008880103-26-000002", "2026-09-13", "2026-09-30", lf, [p_f0, p_f1]),
            ("0008880103-26-000001", "2026-08-13", "2026-08-31", lf, [p_c0, p_c1]),
        ]
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            cdir = _build_3month_cache(root, "8880103", "Synthetic Trust B1-3", "12", months_spec)
            calcs = _run_loan(root, cdir, "8880103", "12")

            self.assertClose(calcs["L12_dscr_M202608"]["value"], D("1.8"), "Code C DSCR")
            self.assertClose(calcs["L12_dscr_M202609"]["value"], D("1.8"), "Code F summed DSCR")
            # Latest month (code P on 6-month period + annual DS) must remain not computed
            self.assertEqual(calcs["L12_dscr"]["value"], "", "Code P must not compute DSCR")
            self.assertIn("not computed", calcs["L12_dscr"]["note"].lower())
            self.assertIn("partial", calcs["L12_dscr"]["note"].lower())
            self.assertEqual(calcs["L12_F1_M202610"]["note"], "not reported")
            self.assertEqual(calcs["L12_F2_M202610"]["note"], "not reported")


if __name__ == "__main__":
    unittest.main()
