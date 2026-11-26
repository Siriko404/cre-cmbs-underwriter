"""C-SPLIT: missing loanStructureCode never treats loan as whole in loan or watch mode."""

import tempfile
import unittest
from pathlib import Path

from tests.fixtures.synthetic.make_synthetic_loan import (
    base_loan_fields,
    base_prop_fields,
    build_cache,
    read_calcs,
    run_loan_cli,
    run_watch_cli,
)


class UnknownSplitTests(unittest.TestCase):
    def test_unknown_split_loan_and_watch(self):
        lf = base_loan_fields(loanStructureCode=None)
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            cdir = build_cache(root, "8880009", "Synthetic Trust 2026-S9", [("16", lf, [base_prop_fields()])])
            pf, pc, pfin, wdir = run_loan_cli(root, cdir, "8880009", "16")
            self.assertEqual(pfin.returncode, 0, pfin.stderr)
            calcs = read_calcs(wdir)
            for key in (
                "L16_split", "L16_balance", "L16_ltv", "L16_debt_yield",
                "L16_annualization_ratio", "L16_annualization",
            ):
                self.assertEqual(calcs[key]["value"], "", key)
                self.assertEqual(calcs[key]["note"], "not computed (split status unknown)", key)
            for p_line in ("P1", "P3", "P5"):
                self.assertTrue(calcs[f"L16_{p_line}_check"]["note"].startswith("not checked"), p_line)
            for s in ("S1", "S2"):
                self.assertEqual(calcs[f"L16_{s}_amount"]["value"], "")
                self.assertEqual(calcs[f"L16_{s}_amount"]["note"], "not sized (split status unknown)")
            # LTV not computed -> rule line 6 (refinance with conditions)
            self.assertEqual(calcs["L16_outcome"]["note"], "refinance with conditions")

            wf, wc, wfin, wwdir = run_watch_cli(root, cdir, "8880009", "16")
            self.assertEqual(wfin.returncode, 0, wfin.stderr)
            wcalcs = read_calcs(wwdir)
            self.assertEqual(wcalcs["L16_outcome"]["note"], "refinance with conditions")


if __name__ == "__main__":
    unittest.main()
