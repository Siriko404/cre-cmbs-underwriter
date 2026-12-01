"""Task 68: unified statement-validity test shared by fetch and finish (B-BAR C12)."""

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
    run_loan_cli,
)
from tests.fixtures.synthetic.rule_c_fixtures import (
    build_multi_month_cache,
    read_calcs,
    read_handoff,
)


class Task68UnifiedStatementWalkTests(unittest.TestCase):
    def test_fetch_and_finish_agree_on_non_full_code_and_walk_to_valid_filing(self):
        """Multi-property loan with code A (Average) on filings 1-3 and code F on
        filing 5: fetch must not stop at filing 1; it walks back to filing 5 so
        finish computes current NOI instead of falling back to underwritten.
        """
        lf = base_loan_fields(
            paymentFrequencyCode="1",
            reportPeriodEndScheduledLoanBalanceAmount="10000000",
            reportPeriodInterestRatePercentage="0.05",
            totalScheduledPrincipalInterestDueAmount="50000",
        )
        avg_p1 = base_prop_fields(
            1,
            mostRecentDebtServiceCoverageCode="A",
            mostRecentNetOperatingIncomeAmount="400000",
            mostRecentDebtServiceAmount="300000",
            mostRecentFinancialsStartDate="2025-01-01",
            mostRecentFinancialsEndDate="2025-12-31",
            netOperatingIncomeSecuritizationAmount="350000",
        )
        avg_p2 = base_prop_fields(
            2,
            mostRecentDebtServiceCoverageCode="A",
            mostRecentNetOperatingIncomeAmount="400000",
            mostRecentDebtServiceAmount="300000",
            mostRecentFinancialsStartDate="2025-01-01",
            mostRecentFinancialsEndDate="2025-12-31",
            netOperatingIncomeSecuritizationAmount="350000",
        )
        full_p1 = base_prop_fields(
            1,
            mostRecentDebtServiceCoverageCode="F",
            mostRecentNetOperatingIncomeAmount="500000",
            mostRecentDebtServiceAmount="300000",
            mostRecentFinancialsStartDate="2025-01-01",
            mostRecentFinancialsEndDate="2025-12-31",
            netOperatingIncomeSecuritizationAmount="350000",
        )
        full_p2 = base_prop_fields(
            2,
            mostRecentDebtServiceCoverageCode="F",
            mostRecentNetOperatingIncomeAmount="460000",
            mostRecentDebtServiceAmount="300000",
            mostRecentFinancialsStartDate="2025-01-01",
            mostRecentFinancialsEndDate="2025-12-31",
            netOperatingIncomeSecuritizationAmount="350000",
        )

        # Direct unit check: has_valid_statement rejects multi-property code A
        codes = abs_mod._load_codes()
        self.assertFalse(
            loans.has_valid_statement({"loan": lf, "properties": [avg_p1, avg_p2]}, codes)
        )
        self.assertTrue(
            loans.has_valid_statement({"loan": lf, "properties": [full_p1, full_p2]}, codes)
        )

        filings_spec = [
            ("0008880680-26-000005", "2026-10-13", "2026-10-31", [("68", lf, [avg_p1, avg_p2])]),
            ("0008880680-26-000004", "2026-09-13", "2026-09-30", [("68", lf, [avg_p1, avg_p2])]),
            ("0008880680-26-000003", "2026-08-13", "2026-08-31", [("68", lf, [avg_p1, avg_p2])]),
            ("0008880680-26-000002", "2026-07-13", "2026-07-31", [("68", lf, [avg_p1, avg_p2])]),
            ("0008880680-26-000001", "2026-06-13", "2026-06-30", [("68", lf, [full_p1, full_p2])]),
        ]
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            cdir = build_multi_month_cache(root, "8880680", "Synthetic Trust Walk68", filings_spec)
            pf, pc, pfin, wdir = run_loan_cli(root, cdir, "8880680", "68")
            self.assertEqual(pfin.returncode, 0, pfin.stderr)
            calcs = read_calcs(wdir)
            self.assertEqual(D(calcs["L68_noi"]["value"]), D("960000"))
            self.assertEqual(
                calcs["L68_noi_basis"]["note"],
                "annual: 2025-01-01 to 2025-12-31; statement from the filing for period ending 2026-06-30",
            )
            md = read_handoff(wdir)
            self.assertIn("statement from the filing for period ending 2026-06-30", md)


if __name__ == "__main__":
    unittest.main()
