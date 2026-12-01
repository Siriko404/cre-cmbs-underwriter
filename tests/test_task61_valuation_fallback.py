"""Task 61: valuation fallback to securitization and exact valuation_basis note (B-BAR C3)."""

from __future__ import annotations

import tempfile
import unittest
from decimal import Decimal as D
from pathlib import Path

from tests.fixtures.synthetic.make_synthetic_loan import (
    base_loan_fields,
    base_prop_fields,
    build_cache,
    run_loan_cli,
)
from tests.fixtures.synthetic.rule_c_fixtures import read_calcs, read_handoff


class Task61ValuationFallbackTests(unittest.TestCase):
    def test_valuation_falls_back_to_securitization_with_exact_basis_note(self):
        lf = base_loan_fields(reportPeriodEndScheduledLoanBalanceAmount="10000000")
        pf_prop = base_prop_fields(
            1,
            mostRecentValuationAmount=None,
            mostRecentValuationDate=None,
            valuationSecuritizationAmount="16000000",
            valuationSecuritizationDate="2021-05-15",
        )
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            cdir = build_cache(
                root, "8880610", "Synthetic Trust ValFallback",
                [("61", lf, [pf_prop])],
                acc_prefix="0008880610",
            )
            pf, pc, pfin, wdir = run_loan_cli(root, cdir, "8880610", "61")
            self.assertEqual(pfin.returncode, 0, pfin.stderr)
            calcs = read_calcs(wdir)
            self.assertEqual(D(calcs["L61_valuation"]["value"]), D("16000000"))
            self.assertEqual(D(calcs["L61_ltv"]["value"]), D("10000000") / D("16000000"))
            self.assertEqual(calcs["L61_valuation_basis"]["note"], "at securitization: 2021-05-15")
            handoff_md = read_handoff(wdir)
            self.assertIn("at securitization: 2021-05-15", handoff_md)


if __name__ == "__main__":
    unittest.main()
