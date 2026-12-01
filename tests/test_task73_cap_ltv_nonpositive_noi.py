"""Task 73: cap-rate-shock LTV when NOI <= 0 prints 'not computed (NOI not positive)'."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from tests.fixtures.synthetic.make_synthetic_loan import (
    base_loan_fields,
    base_prop_fields,
    build_cache,
    run_loan_cli,
)
from tests.fixtures.synthetic.rule_c_fixtures import read_calcs, read_handoff


class Task73CapLtvNonpositiveNoiTests(unittest.TestCase):
    def test_negative_noi_cap_rate_shock_ltv_not_computed(self):
        lf = base_loan_fields(
            paymentFrequencyCode="1",
            reportPeriodEndScheduledLoanBalanceAmount="10000000",
            reportPeriodInterestRatePercentage="0.05",
        )
        prop = base_prop_fields(
            1,
            mostRecentNetOperatingIncomeAmount="-150000",
            mostRecentDebtServiceAmount="500000",
            mostRecentValuationAmount="15000000",
        )
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            cdir = build_cache(
                root, "8880730", "Synthetic Trust NegCap73",
                [("73", lf, [prop])], acc_prefix="0008880730",
            )
            pf, pc, pfin, wdir = run_loan_cli(root, cdir, "8880730", "73")
            self.assertEqual(pfin.returncode, 0, pfin.stderr)
            calcs = read_calcs(wdir)
            for rid in ("L73_cap_p50_ltv", "L73_cap_p100_ltv"):
                self.assertEqual(calcs[rid]["value"], "")
                self.assertEqual(calcs[rid]["note"], "not computed (NOI not positive)")
            md = read_handoff(wdir)
            self.assertIn("not computed (NOI not positive) [L73_cap_p50_ltv]", md)
            self.assertIn("not computed (NOI not positive) [L73_cap_p100_ltv]", md)


if __name__ == "__main__":
    unittest.main()
