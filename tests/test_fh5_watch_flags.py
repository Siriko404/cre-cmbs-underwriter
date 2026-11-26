"""F-H5: watch mode follows the same per-month spec-measure flag rule as loan mode."""

from __future__ import annotations

import csv
import json
import unittest
from datetime import datetime, timezone
from pathlib import Path

from crecredit import check_steps, finish_steps
from tests.fixtures.xml.make_xml import make_xml
from tests.helpers import temp_workdir

NOW = datetime(2026, 11, 26, 12, 0, 0, tzinfo=timezone.utc)


class WatchModeFlagRuleTests(unittest.TestCase):
    def test_watch_mode_uncomputed_month_does_not_fallback_to_raw_property(self):
        base_loan = {
            "maturityDate": "2030-10-31",
            "originationDate": "2020-10-31",
            "originalLoanAmount": "10000000",
            "reportPeriodEndScheduledLoanBalanceAmount": "10000000",
            "scheduledPrincipalBalanceSecuritizationAmount": "10000000",
            "periodicPrincipalAndInterestPaymentSecuritizationAmount": "50000",
            "totalScheduledPrincipalInterestDueAmount": "50000",
            "loanStructureCode": "WL",
            "interestOnlyIndicator": "true",
            "originalInterestOnlyTermNumber": "120",
            "originalAmortizationTermNumber": "0",
            "modifiedIndicator": "false",
            "reportPeriodModificationIndicator": "false",
            "paymentStatusLoanCode": "0",
        }
        good_prop = {
            "mostRecentDebtServiceCoverageCode": "F",
            "mostRecentNetOperatingIncomeAmount": "1200000",
            "mostRecentDebtServiceAmount": "800000",
            "mostRecentDebtServiceCoverageNetOperatingIncomePercentage": "1.50",
            "mostRecentPhysicalOccupancyPercentage": "0.95",
            "netOperatingIncomeSecuritizationAmount": "1200000",
            "debtServiceCoverageNetOperatingIncomeSecuritizationPercentage": "1.50",
            "physicalOccupancySecuritizationPercentage": "0.95",
            "mostRecentFinancialsStartDate": "2026-01-01",
            "mostRecentFinancialsEndDate": "2026-12-31",
            "mostRecentValuationAmount": "15000000",
            "mostRecentValuationDate": "2026-01-01",
            "DefeasedStatusCode": "N",
        }
        # Month 2 has missing DSCR indicator code, yet low raw servicer DSCR (0.50) and raw occ (0.50)
        uncomputed_prop = {
            "mostRecentNetOperatingIncomeAmount": "400000",
            "mostRecentDebtServiceAmount": "800000",
            "mostRecentDebtServiceCoverageNetOperatingIncomePercentage": "0.50",
            "mostRecentPhysicalOccupancyPercentage": "0.50",
            "netOperatingIncomeSecuritizationAmount": "1200000",
            "debtServiceCoverageNetOperatingIncomeSecuritizationPercentage": "1.50",
            "physicalOccupancySecuritizationPercentage": "0.95",
            "mostRecentFinancialsStartDate": "2026-01-01",
            "mostRecentFinancialsEndDate": "2026-12-31",
            "mostRecentValuationAmount": "15000000",
            "mostRecentValuationDate": "2026-01-01",
            "DefeasedStatusCode": "N",
        }
        with temp_workdir() as tmp:
            run = tmp / "run"
            (run / "sources" / "abs").mkdir(parents=True)
            (run / "request.json").write_text(json.dumps({
                "mode": "watch",
                "cik": "9999999",
                "loans": ["6"],
                "months": 2,
                "as_of": "2026-11-26",
            }), encoding="utf-8")
            (run / "sources" / "manifest.json").write_text(json.dumps({
                "files": [], "duplicates": [], "fallbacks": [],
            }), encoding="utf-8")
            (run / "sources" / "abs" / "m1.xml").write_text(
                make_xml(asset_number="6", loan=dict(base_loan, reportingPeriodEndDate="2026-09-30"), properties=[good_prop]),
                encoding="utf-8",
            )
            (run / "sources" / "abs" / "m2.xml").write_text(
                make_xml(asset_number="6", loan=dict(base_loan, reportingPeriodEndDate="2026-10-31"), properties=[uncomputed_prop, dict(uncomputed_prop)]),
                encoding="utf-8",
            )
            check_steps.run()
            finish_steps.run(NOW)
            with (run / "calcs.csv").open(newline="", encoding="utf-8") as fh:
                calcs = {r["id"]: r for r in csv.DictReader(fh)}

        # Month 1: computed -> not raised
        self.assertEqual(calcs["L6_F1_M202609"]["note"], "not raised")
        self.assertEqual(calcs["L6_F2_M202609"]["note"], "not raised")
        self.assertEqual(calcs["L6_F3_M202609"]["note"], "not raised")
        # Month 2: no DSCR indicator code -> not reported (must NOT fall back to raw 0.50)
        self.assertEqual(calcs["L6_F1_M202610"]["note"], "not reported")
        self.assertEqual(calcs["L6_F2_M202610"]["note"], "not reported")
        self.assertEqual(calcs["L6_F3_M202610"]["note"], "not reported")
        self.assertNotIn("mostRecentDebtServiceCoverageNetOperatingIncomePercentage", calcs["L6_F1_M202610"]["inputs"])
        self.assertNotIn("mostRecentPhysicalOccupancyPercentage", calcs["L6_F3_M202610"]["inputs"])


if __name__ == "__main__":
    unittest.main()
