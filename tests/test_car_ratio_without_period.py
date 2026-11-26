"""C-AR (relay link 5): spec 5.1 annualization ratio needs no financial period.

ratio = sum(DS) / (12 * totalScheduledPrincipalInterestDueAmount * whole_share). With the
mostRecentFinancialsStartDate/EndDate elements absent the ratio is still computable; the label is
annual when 0.97 <= ratio <= 1.04, and unclear otherwise (no period test can pass without months).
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
        # DS 1200, P&I 100, share 1: ratio = 1200 / (12 * 100 * 1) = 1.0 -> annual (spec 5.1).
        rows = _rows({"totalScheduledPrincipalInterestDueAmount": "100",
                      "mostRecentDebtServiceCoverageCode": "F"},
                     [{"mostRecentNetOperatingIncomeAmount": "1000",
                       "mostRecentDebtServiceAmount": "1200"}])
        got = _by_id(loans.annualization("L6", rows, Decimal(1)))
        self.assertEqual(got["L6_annualization_ratio"]["value"], Decimal(1))
        self.assertTrue(got["L6_annualization"]["text"].startswith("annual"), got["L6_annualization"])

    def test_zero_debt_service_ratio_is_zero_and_unclear(self):
        # DS 0, P&I 100, share 1: ratio = 0 / 1200 = 0 -> computable; no annual/period test passes -> unclear.
        rows = _rows({"totalScheduledPrincipalInterestDueAmount": "100",
                      "mostRecentDebtServiceCoverageCode": "F"},
                     [{"mostRecentNetOperatingIncomeAmount": "0",
                       "mostRecentDebtServiceAmount": "0"}])
        got = _by_id(loans.annualization("L6", rows, Decimal(1)))
        self.assertEqual(got["L6_annualization_ratio"]["value"], Decimal(0))
        text = got["L6_annualization"]["text"]
        self.assertTrue(text.startswith("unclear"), text)
        self.assertNotIn("not computed", text)


if __name__ == "__main__":
    unittest.main()
