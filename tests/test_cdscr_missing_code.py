"""C-DSCR: missing mostRecentDebtServiceCoverageCode on 1-property vs 2+-property loans."""

import tempfile
import unittest
from decimal import Decimal
from pathlib import Path

from tests.fixtures.synthetic.make_synthetic_loan import (
    base_loan_fields,
    base_prop_fields,
    build_cache,
    read_calcs,
    run_loan_cli,
    run_watch_cli,
)


class MissingDscrCodeTests(unittest.TestCase):
    def test_one_property_missing_code_computes_loan_and_watch(self):
        # Hand derivation: 1 property, 1 filled, no DSCR indicator code -> spec 5.1 step 2
        # takes single filled property: NOI=900,000, DS=500,000, DSCR=900000/500000=1.8,
        # occupancy=0.95; F1-F3 all not raised; P4 pass (1.8 >= 1.25); outcome rule line 7.
        p1 = base_prop_fields(1, mostRecentDebtServiceCoverageCode=None)
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            cdir = build_cache(root, "8880006", "Synthetic Trust 2026-S6", [("12", base_loan_fields(), [p1])])
            pf, pc, pfin, wdir = run_loan_cli(root, cdir, "8880006", "12")
            self.assertEqual(pf.returncode, 0, pf.stderr)
            self.assertEqual(pc.returncode, 0, pc.stderr)
            self.assertEqual(pfin.returncode, 0, pfin.stderr)
            calcs = read_calcs(wdir)
            self.assertNotEqual(calcs["L12_noi"]["value"], "", calcs["L12_noi"]["note"])
            self.assertEqual(Decimal(calcs["L12_noi"]["value"]), Decimal("900000"))
            self.assertEqual(Decimal(calcs["L12_ds"]["value"]), Decimal("500000"))
            self.assertEqual(Decimal(calcs["L12_dscr"]["value"]), Decimal("1.8"))
            self.assertEqual(Decimal(calcs["L12_occupancy"]["value"]), Decimal("0.95"))
            self.assertEqual(calcs["L12_F1_M202610"]["note"], "not raised")
            self.assertEqual(calcs["L12_F2_M202610"]["note"], "not raised")
            self.assertEqual(calcs["L12_F3_M202610"]["note"], "not raised")
            self.assertEqual(calcs["L12_P4_check"]["note"], "pass")
            self.assertEqual(calcs["L12_outcome"]["note"], "renew / refinance as proposed")

            wf, wc, wfin, wwdir = run_watch_cli(root, cdir, "8880006", "12")
            self.assertEqual(wfin.returncode, 0, wfin.stderr)
            wcalcs = read_calcs(wwdir)
            for m in ("202608", "202609", "202610"):
                self.assertEqual(wcalcs[f"L12_F1_M{m}"]["note"], "not raised")
                self.assertEqual(wcalcs[f"L12_F2_M{m}"]["note"], "not raised")
                self.assertEqual(wcalcs[f"L12_F3_M{m}"]["note"], "not raised")

    def test_two_properties_missing_code_stays_not_computed(self):
        p1 = base_prop_fields(1, mostRecentDebtServiceCoverageCode=None)
        p2 = base_prop_fields(2, mostRecentDebtServiceCoverageCode=None)
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            cdir = build_cache(root, "8880006", "Synthetic Trust 2026-S6", [("13", base_loan_fields(), [p1, p2])])
            pf, pc, pfin, wdir = run_loan_cli(root, cdir, "8880006", "13")
            self.assertEqual(pfin.returncode, 0, pfin.stderr)
            calcs = read_calcs(wdir)
            # Rule Set C (JUDGE-RULES): all properties have NOI + shared statement dates -> summed
            self.assertEqual(calcs["L13_noi"]["value"], "1800000")
            self.assertEqual(calcs["L13_ds"]["value"], "1000000")
            self.assertEqual(calcs["L13_dscr"]["value"], "1.8")
            self.assertEqual(calcs["L13_occupancy"]["value"], "")

            wf, wc, wfin, wwdir = run_watch_cli(root, cdir, "8880006", "13")
            self.assertEqual(wfin.returncode, 0, wfin.stderr)
            wcalcs = read_calcs(wwdir)
            for m in ("202608", "202609", "202610"):
                self.assertEqual(wcalcs[f"L13_F1_M{m}"]["note"], "not raised")


if __name__ == "__main__":
    unittest.main()
