"""Task 64: verdict rule C10 and P1 supervisory LTV label C8."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from crecredit import policy
from tests.fixtures.synthetic.make_synthetic_loan import (
    base_loan_fields,
    base_prop_fields,
    build_cache,
    run_loan_cli,
)
from tests.fixtures.synthetic.rule_c_fixtures import read_calcs, read_handoff


class Task64VerdictAndP1Tests(unittest.TestCase):
    def test_missing_ltv_gives_not_completed_rule_line_3(self):
        lf = base_loan_fields(paymentFrequencyCode="1")
        prop = base_prop_fields(
            1,
            mostRecentValuationAmount=None,
            mostRecentValuationDate=None,
            valuationSecuritizationAmount=None,
            valuationSecuritizationDate=None,
        )
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            cdir = build_cache(root, "8880640", "Synthetic Trust NoVal", [("64", lf, [prop])], acc_prefix="0008880640")
            pf, pc, pfin, wdir = run_loan_cli(root, cdir, "8880640", "64")
            self.assertEqual(pfin.returncode, 0, pfin.stderr)
            calcs = read_calcs(wdir)
            self.assertNotEqual(calcs["L64_dscr"]["value"], "")
            self.assertEqual(calcs["L64_ltv"]["value"], "")
            self.assertEqual(calcs["L64_outcome"]["note"], "not completed (data missing)")
            self.assertEqual(calcs["L64_rule_line"]["value"], "3")

    def test_underwritten_verdict_prints_basis_note_line(self):
        lf = base_loan_fields(paymentFrequencyCode="1", totalScheduledPrincipalInterestDueAmount="50000")
        prop = base_prop_fields(
            1,
            mostRecentNetOperatingIncomeAmount=None,
            mostRecentDebtServiceAmount=None,
            mostRecentFinancialsStartDate=None,
            mostRecentFinancialsEndDate=None,
            mostRecentValuationAmount=None,
            mostRecentValuationDate=None,
            valuationSecuritizationAmount="16000000",
            valuationSecuritizationDate="2021-05-15",
            netOperatingIncomeSecuritizationAmount="900000",
        )
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            cdir = build_cache(root, "8880641", "Synthetic Trust UWBasis", [("64", lf, [prop])], acc_prefix="0008880641")
            pf, pc, pfin, wdir = run_loan_cli(root, cdir, "8880641", "64")
            self.assertEqual(pfin.returncode, 0, pfin.stderr)
            md = read_handoff(wdir)
            self.assertIn("Basis note: verdict uses underwritten NOI at securitization", md)
            self.assertIn("valuation at securitization", md)

    def test_p1_label_verified_c8(self):
        label = policy.load()["ltv_ceiling_improved"]["label"]
        self.assertNotIn("unverified", label.lower())
        self.assertIn("12 CFR Part 34", label)


if __name__ == "__main__":
    unittest.main()
