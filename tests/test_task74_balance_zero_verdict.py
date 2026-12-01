"""Task 74: reconcile balance-0 loans without end-state code against rule C10."""

from __future__ import annotations

import tempfile
import unittest
from decimal import Decimal as D
from pathlib import Path

from crecredit import cre_decide, policy, rows
from tests.fixtures.synthetic.make_synthetic_loan import (
    base_loan_fields,
    base_prop_fields,
    build_cache,
    run_loan_cli,
)
from tests.fixtures.synthetic.rule_c_fixtures import read_calcs


class Task74BalanceZeroVerdictTests(unittest.TestCase):
    def test_balance_zero_without_end_state_code_is_liquidated_rule_line_1(self):
        """A loan with ending scheduled balance 0 and no liquidationPrepaymentCode
        or DefeasedStatusCode is a paid-off (liquidated) end state -> rule line 1,
        taking precedence over C10 rule line 3 even when NOI/valuation are absent.
        """
        lf = base_loan_fields(
            reportPeriodEndScheduledLoanBalanceAmount="0",
            liquidationPrepaymentCode=None,
        )
        prop = base_prop_fields(
            1,
            DefeasedStatusCode=None,
            mostRecentNetOperatingIncomeAmount=None,
            mostRecentValuationAmount=None,
            valuationSecuritizationAmount=None,
            netOperatingIncomeSecuritizationAmount=None,
        )
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            cdir = build_cache(
                root, "8880740", "Synthetic Trust BalZero74",
                [("74", lf, [prop])], acc_prefix="0008880740",
            )
            pf, pc, pfin, wdir = run_loan_cli(root, cdir, "8880740", "74")
            self.assertEqual(pfin.returncode, 0, pfin.stderr)
            calcs = read_calcs(wdir)
            self.assertEqual(calcs["L74_liquidated"]["note"], "liquidated")
            self.assertEqual(calcs["L74_outcome"]["note"], "not graded (liquidated)")
            self.assertEqual(calcs["L74_rule_line"]["value"], "1")

    def test_non_end_state_zero_balance_still_obeys_c10(self):
        """When a loan is not liquidated/defeased, C10 requires both DSCR and LTV
        to be computed before issuing a graded verdict.
        """
        pol = policy.load()
        base = [
            rows.note("L74_liquidated", "not liquidated", []),
            rows.note("L74_defeased", "not defeased", []),
            rows.derived("L74_balance", D("0"), [], "0"),
            rows.derived("L74_dscr", D("1.50"), [], "1.50"),
            rows.note("L74_ltv", "not computed (valuation missing)", []),
        ]
        out = {r["id"]: r for r in cre_decide.decide("L74", base, pol, "loan")}
        self.assertEqual(out["L74_rule_line"]["value"], D("3"))
        self.assertEqual(out["L74_outcome"]["text"], "not completed (data missing)")


if __name__ == "__main__":
    unittest.main()
