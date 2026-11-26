"""F-H4: earlier months' flags use per-month spec 5.1/5.2 measures, not raw property elements."""

from __future__ import annotations

import csv
import json
import unittest
from datetime import datetime, timezone
from pathlib import Path

from crecredit import check_steps, finish_steps, paths
from tests.fixtures.xml.make_xml import make_xml
from tests.helpers import temp_workdir

NOW = datetime(2026, 11, 26, 12, 0, 0, tzinfo=timezone.utc)


def _run_multi_month_loan(tmp: Path, asset: str, filings: list[tuple[str, dict, list[dict]]]):
    run = tmp / "run"
    (run / "sources" / "abs").mkdir(parents=True)
    (run / "request.json").write_text(json.dumps({
        "mode": "loan",
        "cik": "9999999",
        "asset": asset,
        "as_of": "2026-11-26",
    }), encoding="utf-8")
    (run / "sources" / "manifest.json").write_text(json.dumps({
        "files": [],
        "duplicates": [],
        "fallbacks": [],
        "prospectus": None,
    }), encoding="utf-8")
    for fname, loan_fields, props in filings:
        (run / "sources" / "abs" / fname).write_text(
            make_xml(asset_number=asset, loan=loan_fields, properties=props),
            encoding="utf-8",
        )
    (run / "rows.json").write_text(json.dumps({
        "mode": "loan", "asset": asset, "rows": [],
    }), encoding="utf-8")
    check_steps.run()
    finish_steps.run(NOW)
    with (run / "calcs.csv").open(newline="", encoding="utf-8") as fh:
        return {r["id"]: r for r in csv.DictReader(fh)}


class EarlierMonthsFlagsTests(unittest.TestCase):
    def test_consolidated_multi_property_earlier_months_compute_f2_not_raw_cite(self):
        # Mirrors gc40-13: 4 properties, Consolidated (C), only P1 has NOI/DS, noi_uw=0 -> dscr_uw=0.
        base_loan = {
            "maturityDate": "2029-05-06",
            "originationDate": "2019-05-06",
            "originalLoanAmount": "20470000",
            "reportPeriodEndScheduledLoanBalanceAmount": "20470000",
            "scheduledPrincipalBalanceSecuritizationAmount": "20470000",
            "periodicPrincipalAndInterestPaymentSecuritizationAmount": "81027.08",
            "totalScheduledPrincipalInterestDueAmount": "81027.08",
            "loanStructureCode": "WL",
            "interestOnlyIndicator": "true",
            "originalInterestOnlyTermNumber": "120",
            "originalAmortizationTermNumber": "0",
            "modifiedIndicator": "false",
            "reportPeriodModificationIndicator": "false",
            "paymentStatusLoanCode": "0",
        }
        empty_prop = {
            "mostRecentDebtServiceCoverageCode": "C",
            "netOperatingIncomeSecuritizationAmount": "0",
            "physicalOccupancySecuritizationPercentage": "1.0",
            "mostRecentValuationAmount": "7312500",
            "mostRecentValuationDate": "2019-04-01",
            "DefeasedStatusCode": "N",
        }
        p1 = {
            "mostRecentDebtServiceCoverageCode": "C",
            "mostRecentNetOperatingIncomeAmount": "481155.392",
            "mostRecentDebtServiceAmount": "246457.39",
            "mostRecentDebtServiceCoverageNetOperatingIncomePercentage": "1.9523",
            "mostRecentPhysicalOccupancyPercentage": "1.0",
            "netOperatingIncomeSecuritizationAmount": "0",
            "physicalOccupancySecuritizationPercentage": "1.0",
            "mostRecentFinancialsStartDate": "2026-01-01",
            "mostRecentFinancialsEndDate": "2026-03-31",
            "mostRecentValuationAmount": "7312500",
            "mostRecentValuationDate": "2019-04-01",
            "DefeasedStatusCode": "N",
        }
        filings = [
            ("m1.xml", dict(base_loan, reportingPeriodEndDate="2026-09-08"), [empty_prop, p1, empty_prop, empty_prop]),
            ("m2.xml", dict(base_loan, reportingPeriodEndDate="2026-10-06"), [empty_prop, p1, empty_prop, empty_prop]),
            ("m3.xml", dict(base_loan, reportingPeriodEndDate="2026-11-06"), [empty_prop, p1, empty_prop, empty_prop]),
        ]
        with temp_workdir() as tmp:
            calcs = _run_multi_month_loan(tmp, "13", filings)
        for month in ("202609", "202610", "202611"):
            self.assertEqual(calcs[f"L13_F1_M{month}"]["note"], "not raised", month)
            self.assertEqual(calcs[f"L13_F2_M{month}"]["note"], "not raised", month)
            self.assertEqual(calcs[f"L13_F3_M{month}"]["note"], "not raised", month)
            self.assertNotIn("mostRecentDebtServiceCoverageNetOperatingIncomePercentage", calcs[f"L13_F1_M{month}"]["inputs"])
            self.assertNotIn("mostRecentDebtServiceCoverageNetOperatingIncomePercentage", calcs[f"L13_F2_M{month}"]["inputs"])
            self.assertNotIn("mostRecentPhysicalOccupancyPercentage", calcs[f"L13_F3_M{month}"]["inputs"])
            if month != "202611":
                self.assertIn(f"L13_dscr_M{month}", calcs[f"L13_F1_M{month}"]["inputs"])
                self.assertIn(f"L13_dscr_uw_M{month}", calcs[f"L13_F2_M{month}"]["inputs"])

    def test_full_multi_property_missing_noi_earlier_months_are_not_reported(self):
        # Mirrors ubs19c16-16: 2 properties, Full (F), only P0 has NOI/DS and low raw DSCR/occ.
        base_loan = {
            "maturityDate": "2029-03-06",
            "originationDate": "2019-03-06",
            "originalLoanAmount": "16700000",
            "reportPeriodEndScheduledLoanBalanceAmount": "16700000",
            "scheduledPrincipalBalanceSecuritizationAmount": "16700000",
            "periodicPrincipalAndInterestPaymentSecuritizationAmount": "85682.28",
            "totalScheduledPrincipalInterestDueAmount": "85682.28",
            "loanStructureCode": "WL",
            "interestOnlyIndicator": "false",
            "originalAmortizationTermNumber": "360",
            "modifiedIndicator": "true",
            "reportPeriodModificationIndicator": "false",
            "paymentStatusLoanCode": "3",
            "mostRecentSpecialServicerTransferDate": "2024-01-22",
        }
        p0 = {
            "mostRecentDebtServiceCoverageCode": "F",
            "mostRecentNetOperatingIncomeAmount": "27356.33",
            "mostRecentDebtServiceAmount": "306221.52",
            "mostRecentDebtServiceCoverageNetOperatingIncomePercentage": "0.0893",
            "mostRecentPhysicalOccupancyPercentage": "0.7143",
            "netOperatingIncomeSecuritizationAmount": "495242",
            "physicalOccupancySecuritizationPercentage": "0.96",
            "mostRecentFinancialsStartDate": "2026-01-01",
            "mostRecentFinancialsEndDate": "2026-03-31",
            "mostRecentValuationAmount": "8000000",
            "mostRecentValuationDate": "2025-01-01",
            "DefeasedStatusCode": "X",
        }
        p1 = {
            "mostRecentDebtServiceCoverageCode": "F",
            "netOperatingIncomeSecuritizationAmount": "420793",
            "physicalOccupancySecuritizationPercentage": "0.98",
            "mostRecentValuationAmount": "8000000",
            "mostRecentValuationDate": "2025-01-01",
            "DefeasedStatusCode": "X",
        }
        filings = [
            ("m1.xml", dict(base_loan, reportingPeriodEndDate="2026-08-11"), [p0, p1]),
            ("m2.xml", dict(base_loan, reportingPeriodEndDate="2026-09-11"), [p0, p1]),
            ("m3.xml", dict(base_loan, reportingPeriodEndDate="2026-10-13"), [p0, p1]),
        ]
        with temp_workdir() as tmp:
            calcs = _run_multi_month_loan(tmp, "16", filings)
        for month in ("202608", "202609", "202610"):
            self.assertEqual(calcs[f"L16_F1_M{month}"]["note"], "not reported", month)
            self.assertEqual(calcs[f"L16_F2_M{month}"]["note"], "not reported", month)
            self.assertEqual(calcs[f"L16_F3_M{month}"]["note"], "not reported", month)
            self.assertEqual(calcs[f"L16_F5_M{month}"]["note"], "raised", month)
            self.assertEqual(calcs[f"L16_F6_M{month}"]["note"], "raised", month)
            self.assertEqual(calcs[f"L16_F7_M{month}"]["note"], "raised", month)


if __name__ == "__main__":
    unittest.main()
