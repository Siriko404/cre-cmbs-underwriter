"""Task 72: consolidated statement code C on multi-property loans (B-BAR C13 / V3-4)."""

from __future__ import annotations

import tempfile
import unittest
from decimal import Decimal as D
from pathlib import Path

from crecredit import abs as abs_mod
from crecredit import loans
from tests.fixtures.synthetic.make_synthetic_loan import (
    base_loan_fields,
    base_prop_fields,
    build_cache,
    run_loan_cli,
)
from tests.fixtures.synthetic.rule_c_fixtures import read_calcs


class Task72ConsolidatedCodeCTests(unittest.TestCase):
    def test_code_c_on_all_properties_and_noi_on_second_property_not_multiplied(self):
        lf = base_loan_fields(
            paymentFrequencyCode="1",
            reportPeriodEndScheduledLoanBalanceAmount="10000000",
            reportPeriodInterestRatePercentage="0.05",
            totalScheduledPrincipalInterestDueAmount="50000",
        )
        p0 = base_prop_fields(
            1,
            mostRecentDebtServiceCoverageCode="C",
            mostRecentNetOperatingIncomeAmount=None,
            mostRecentDebtServiceAmount=None,
            mostRecentFinancialsStartDate=None,
            mostRecentFinancialsEndDate=None,
            mostRecentValuationAmount="6000000",
            valuationSecuritizationAmount="6000000",
            netOperatingIncomeSecuritizationAmount="400000",
        )
        p1 = base_prop_fields(
            2,
            mostRecentDebtServiceCoverageCode="C",
            mostRecentNetOperatingIncomeAmount="1200000",
            mostRecentDebtServiceAmount="600000",
            mostRecentFinancialsStartDate="2025-01-01",
            mostRecentFinancialsEndDate="2025-12-31",
            mostRecentValuationAmount="5000000",
            valuationSecuritizationAmount="5000000",
            netOperatingIncomeSecuritizationAmount="400000",
        )
        p2 = base_prop_fields(
            3,
            mostRecentDebtServiceCoverageCode="C",
            mostRecentNetOperatingIncomeAmount=None,
            mostRecentDebtServiceAmount=None,
            mostRecentFinancialsStartDate=None,
            mostRecentFinancialsEndDate=None,
            mostRecentValuationAmount="5000000",
            valuationSecuritizationAmount="5000000",
            netOperatingIncomeSecuritizationAmount="400000",
        )
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            cdir = build_cache(
                root, "8880720", "Synthetic Trust Consol72",
                [("72", lf, [p0, p1, p2])], acc_prefix="0008880720",
            )
            pf, pc, pfin, wdir = run_loan_cli(root, cdir, "8880720", "72")
            self.assertEqual(pfin.returncode, 0, pfin.stderr)
            calcs = read_calcs(wdir)
            self.assertEqual(D(calcs["L72_noi"]["value"]), D("1200000"))
            self.assertEqual(D(calcs["L72_ds"]["value"]), D("600000"))
            self.assertEqual(D(calcs["L72_dscr"]["value"]), D("2"))
            self.assertEqual(calcs["L72_noi_basis"]["note"], "annual: 2025-01-01 to 2025-12-31")

    def test_mixed_code_c_and_a_rejected_as_consolidated(self):
        codes = abs_mod._load_codes()
        p0 = base_prop_fields(1, mostRecentDebtServiceCoverageCode="C")
        p1 = base_prop_fields(
            2,
            mostRecentDebtServiceCoverageCode="A",
            mostRecentNetOperatingIncomeAmount=None,
            mostRecentDebtServiceAmount=None,
            mostRecentFinancialsStartDate=None,
            mostRecentFinancialsEndDate=None,
        )
        self.assertFalse(
            loans.has_valid_statement({"loan": base_loan_fields(), "properties": [p0, p1]}, codes)
        )


if __name__ == "__main__":
    unittest.main()
