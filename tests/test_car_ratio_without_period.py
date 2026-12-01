"""Rule Set C (B-BAR C4): a filed NOI without statement dates does not count as
a current operating statement; C4 applies (or none when no underwritten NOI).
"""

import unittest
from decimal import Decimal

from crecredit import loans
from tests.test_loans import _parse
from tests.fixtures.xml.make_xml import make_xml


def _rows(loan, props):
    xml = make_xml(loan, props, asset_number="6")
    path, parsed = _parse(xml)
    return loans.rows_for(path.parent, path.name, "6", parsed["6"])


def _by_id(result):
    return {r["id"]: r for r in result}


class RatioWithoutPeriodTests(unittest.TestCase):
    def test_annual_ratio_without_period(self):
        rows = _rows({"totalScheduledPrincipalInterestDueAmount": "100",
                      "mostRecentDebtServiceCoverageCode": "F"},
                     [{"mostRecentNetOperatingIncomeAmount": "1000",
                       "mostRecentDebtServiceAmount": "1200"}])
        got = _by_id(loans.annualization("L6", rows, Decimal(1)))
        self.assertEqual(
            got["L6_noi_basis"]["text"],
            "none: no operating statement filed in the searched filings",
        )
        self.assertEqual(got["L6_annualization"]["text"], "not computed (no operating statement filed)")

    def test_zero_debt_service_ratio_is_zero_and_unclear(self):
        rows = _rows({"totalScheduledPrincipalInterestDueAmount": "100",
                      "mostRecentDebtServiceCoverageCode": "F"},
                     [{"mostRecentNetOperatingIncomeAmount": "0",
                       "mostRecentDebtServiceAmount": "0"}])
        got = _by_id(loans.annualization("L6", rows, Decimal(1)))
        self.assertEqual(
            got["L6_noi_basis"]["text"],
            "none: no operating statement filed in the searched filings",
        )
        self.assertEqual(got["L6_noi"]["kind"], "note")


if __name__ == "__main__":
    unittest.main()
