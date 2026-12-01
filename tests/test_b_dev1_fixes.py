"""Dev run 1 fixes (Mgr B, after Gemini call 1), synthetic numbers only.

1. JUDGE-RULES line 18 + B-BAR desk choice (spec 5.1 ratio test): the
   servicer-annualized test has no months limit, so a 12-month statement whose
   filed DS / (12 x scheduled P&I x share) is in 0.97..1.04 is labelled
   "annual (servicer-annualized)".
2. JUDGE-RULES line 32: "mixed dates <d1>, <d2>" lists the dates in order
   (sorted), so the label does not depend on property order.
3. JUDGE-RULES line 22 / B-BAR C12: only the statement (NOI, DS, its dates and
   code) is borrowed from an older filing; occupancy stays from the latest one.
"""

import tempfile
import unittest
from decimal import Decimal
from pathlib import Path

from crecredit import finish_steps, loans
from tests.fixtures.xml.make_xml import make_xml


def _rows(lf, props, asset="7"):
    xml = make_xml(lf, props, asset_number=asset)
    tmp = tempfile.NamedTemporaryFile("w", suffix=".xml", delete=False)
    tmp.write(xml)
    tmp.close()
    path = Path(tmp.name)
    parsed = loans.parse(path)
    return loans.rows_for(path.parent, path.name, asset, parsed[asset])


class ServicerAnnualizedTwelveMonthTests(unittest.TestCase):
    # Inverted 2026-11-27 (Overseer ruling Q5; B-BAR M4 outranks JUDGE-RULES line 18):
    # a 12-month statement is "annual" even when the DS ratio is in band.
    def test_twelve_month_statement_with_ratio_one_stays_annual(self):
        rows = _rows(
            {"totalScheduledPrincipalInterestDueAmount": "250",
             "mostRecentDebtServiceCoverageCode": "F"},
            [{"mostRecentNetOperatingIncomeAmount": "4500",
              "mostRecentDebtServiceAmount": "3000",
              "mostRecentFinancialsStartDate": "07-01-2025",
              "mostRecentFinancialsEndDate": "06-30-2026",
              "netOperatingIncomeSecuritizationAmount": "5000"}],
        )
        result = loans.annualization("L7", rows, Decimal(1))
        by_id = {r["id"]: r for r in result}
        self.assertEqual(by_id["L7_noi_basis"]["text"],
                         "annual: 2025-07-01 to 2026-06-30")
        self.assertEqual(Decimal(str(by_id["L7_dscr"]["value"])), Decimal("1.5"))

    def test_eleven_month_statement_with_ratio_one_is_servicer_annualized(self):
        rows = _rows(
            {"totalScheduledPrincipalInterestDueAmount": "250",
             "mostRecentDebtServiceCoverageCode": "F"},
            [{"mostRecentNetOperatingIncomeAmount": "4500",
              "mostRecentDebtServiceAmount": "3000",
              "mostRecentFinancialsStartDate": "08-01-2025",
              "mostRecentFinancialsEndDate": "06-30-2026",
              "netOperatingIncomeSecuritizationAmount": "5000"}],
        )
        result = loans.annualization("L7", rows, Decimal(1))
        by_id = {r["id"]: r for r in result}
        self.assertEqual(by_id["L7_noi_basis"]["text"],
                         "annual (servicer-annualized): 2025-08-01 to 2026-06-30")

    def test_twelve_month_statement_outside_band_stays_annual(self):
        rows = _rows(
            {"totalScheduledPrincipalInterestDueAmount": "250",
             "mostRecentDebtServiceCoverageCode": "F"},
            [{"mostRecentNetOperatingIncomeAmount": "4500",
              "mostRecentDebtServiceAmount": "2400",
              "mostRecentFinancialsStartDate": "07-01-2025",
              "mostRecentFinancialsEndDate": "06-30-2026",
              "netOperatingIncomeSecuritizationAmount": "5000"}],
        )
        result = loans.annualization("L7", rows, Decimal(1))
        by_id = {r["id"]: r for r in result}
        self.assertEqual(by_id["L7_noi_basis"]["text"], "annual: 2025-07-01 to 2026-06-30")


class MixedDatesSortedTests(unittest.TestCase):
    def test_mixed_dates_are_listed_in_date_order(self):
        properties = {
            0: {"mostRecentValuationDate": {"id": "a", "raw_text": "07-20-2022"}},
            1: {"mostRecentValuationDate": {"id": "b", "raw_text": "07-14-2022"}},
            2: {"mostRecentValuationDate": {"id": "c", "raw_text": "2022-07-20"}},
        }
        text, refs = loans._format_valuation_dates([0, 1, 2], properties, "mostRecentValuationDate")
        self.assertEqual(text, "mixed dates 2022-07-14, 2022-07-20")
        self.assertEqual(refs, ["a", "b", "c"])


class OccupancyNotBorrowedTests(unittest.TestCase):
    def test_older_statement_merge_keeps_latest_occupancy_rows(self):
        latest = [
            {"level": "property", "element": "mostRecentPhysicalOccupancyPercentage", "id": "new_occ"},
            {"level": "property", "element": "mostRecentNetOperatingIncomeAmount", "id": "new_noi"},
            {"level": "loan", "element": "reportPeriodEndScheduledLoanBalanceAmount", "id": "new_bal"},
        ]
        older = [
            {"level": "property", "element": "mostRecentPhysicalOccupancyPercentage", "id": "old_occ"},
            {"level": "property", "element": "mostRecentNetOperatingIncomeAmount", "id": "old_noi"},
            {"level": "property", "element": "mostRecentFinancialsEndDate", "id": "old_end"},
        ]
        ids = {r["id"] for r in finish_steps._merge_older_statement(latest, older)}
        self.assertEqual(ids, {"new_occ", "new_bal", "old_noi", "old_end"})


if __name__ == "__main__":
    unittest.main()
