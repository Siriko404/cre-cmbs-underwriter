"""Task 59: 12-filing statement window walk-back (B-BAR C12)."""

from __future__ import annotations

import tempfile
import unittest
from decimal import Decimal as D
from pathlib import Path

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


class Task59StatementWindowTests(unittest.TestCase):
    def test_statement_found_in_fifth_older_filing(self):
        lf = base_loan_fields(
            paymentFrequencyCode="1",
            reportPeriodEndScheduledLoanBalanceAmount="10000000",
            reportPeriodInterestRatePercentage="0.05",
        )
        no_stmt_prop = base_prop_fields(
            1,
            mostRecentNetOperatingIncomeAmount=None,
            mostRecentDebtServiceAmount=None,
            mostRecentFinancialsStartDate=None,
            mostRecentFinancialsEndDate=None,
            mostRecentDebtServiceCoverageCode=None,
        )
        valid_stmt_prop = base_prop_fields(
            1,
            mostRecentNetOperatingIncomeAmount="960000",
            mostRecentDebtServiceAmount="600000",
            mostRecentFinancialsStartDate="2025-01-01",
            mostRecentFinancialsEndDate="2025-12-31",
            mostRecentDebtServiceCoverageCode="F",
        )
        # 5 monthly filings: latest 4 lack a statement; 5th (2026-06-30) has one
        filings_spec = [
            ("0008880590-26-000005", "2026-10-13", "2026-10-31", [("50", lf, [no_stmt_prop])]),
            ("0008880590-26-000004", "2026-09-13", "2026-09-30", [("50", lf, [no_stmt_prop])]),
            ("0008880590-26-000003", "2026-08-13", "2026-08-31", [("50", lf, [no_stmt_prop])]),
            ("0008880590-26-000002", "2026-07-13", "2026-07-31", [("50", lf, [no_stmt_prop])]),
            ("0008880590-26-000001", "2026-06-13", "2026-06-30", [("50", lf, [valid_stmt_prop])]),
        ]
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            cdir = build_multi_month_cache(root, "8880590", "Synthetic Trust 2026-C12", filings_spec)
            pf, pc, pfin, wdir = run_loan_cli(root, cdir, "8880590", "50")
            self.assertEqual(pf.returncode, 0, pf.stderr)
            self.assertEqual(pc.returncode, 0, pc.stderr)
            self.assertEqual(pfin.returncode, 0, pfin.stderr)
            calcs = read_calcs(wdir)
            self.assertEqual(D(calcs["L50_noi"]["value"]), D("960000"))
            self.assertEqual(D(calcs["L50_ds"]["value"]), D("600000"))
            self.assertEqual(D(calcs["L50_dscr"]["value"]), D("1.6"))
            expected_basis = (
                "annual: 2025-01-01 to 2025-12-31; "
                "statement from the filing for period ending 2026-06-30"
            )
            self.assertEqual(calcs["L50_noi_basis"]["note"], expected_basis)
            self.assertIn(expected_basis, read_handoff(wdir))


if __name__ == "__main__":
    unittest.main()
