"""Task 60: curtailment codes (1, 10, 11) are not liquidation end states (JUDGE-RULES)."""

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
from tests.fixtures.synthetic.rule_c_fixtures import read_calcs


class Task60CurtailmentNotLiquidatedTests(unittest.TestCase):
    def test_curtailment_codes_1_10_11_are_not_liquidated(self):
        for code in ("1", "10", "11"):
            with self.subTest(code=code), tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp)
                lf = base_loan_fields(
                    liquidationPrepaymentCode=code,
                    reportPeriodEndScheduledLoanBalanceAmount="9500000",
                )
                cdir = build_cache(
                    root, f"888060{code[-1]}", f"Synthetic Trust Curtail {code}",
                    [("60", lf, [base_prop_fields()])],
                    acc_prefix=f"000888060{code[-1]}",
                )
                pf, pc, pfin, wdir = run_loan_cli(root, cdir, f"888060{code[-1]}", "60")
                self.assertEqual(pfin.returncode, 0, pfin.stderr)
                calcs = read_calcs(wdir)
                self.assertEqual(calcs["L60_liquidated"]["note"], "not liquidated")
                self.assertNotEqual(calcs["L60_outcome"]["note"], "not graded (liquidated)")


if __name__ == "__main__":
    unittest.main()
