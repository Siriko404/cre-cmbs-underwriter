"""C-ID: asset numbers containing a dot (e.g. 4.02) work end to end."""

import csv
import tempfile
import unittest
from decimal import Decimal
from pathlib import Path

from crecredit import handoff
from tests.fixtures.synthetic.make_synthetic_loan import (
    base_loan_fields,
    base_prop_fields,
    build_cache,
    read_calcs,
    read_data,
    run_loan_cli,
    run_watch_cli,
)


class DottedAssetTests(unittest.TestCase):
    def test_dotted_asset_loan_and_watch_e2e(self):
        # Hand derivation: balance=10,000,000, valuation=15,000,000 -> LTV=2/3;
        # NOI=900,000, DS=500,000 -> DSCR=1.80x; DY=0.09 -> rule line 7.
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            cdir = build_cache(
                root, "8880001", "Synthetic Trust 2026-S1",
                [("4.02", base_loan_fields(), [base_prop_fields()])],
            )
            pf, pc, pfin, wdir = run_loan_cli(root, cdir, "8880001", "4.02")
            self.assertEqual(pf.returncode, 0, pf.stderr)
            self.assertEqual(pc.returncode, 0, pc.stderr)
            self.assertEqual(pfin.returncode, 0, pfin.stderr)
            calcs = read_calcs(wdir)
            self.assertNotEqual(calcs["L4.02_dscr"]["value"], "")
            self.assertEqual(Decimal(calcs["L4.02_dscr"]["value"]), Decimal("1.8"))
            self.assertAlmostEqual(float(calcs["L4.02_ltv"]["value"]), 10_000_000 / 15_000_000, places=6)
            self.assertEqual(calcs["L4.02_outcome"]["note"], "renew / refinance as proposed")
            md = (wdir / "run" / "handoff.md").read_text(encoding="utf-8")
            with (wdir / "run" / "calcs.csv").open(newline="", encoding="utf-8") as fh:
                calcs_list = list(csv.DictReader(fh))
            self.assertEqual(handoff.audit(md, read_data(wdir), calcs_list), [])

            wf, wc, wfin, wwdir = run_watch_cli(root, cdir, "8880001", "4.02")
            self.assertEqual(wf.returncode, 0, wf.stderr)
            self.assertEqual(wc.returncode, 0, wc.stderr)
            self.assertEqual(wfin.returncode, 0, wfin.stderr)
            wcalcs = read_calcs(wwdir)
            self.assertEqual(wcalcs["L4.02_outcome"]["note"], "renew / refinance as proposed")

    def test_malformed_dotted_tags_still_rejected(self):
        calcs = [{"id": "L4.02_dscr", "value": "1.80", "note": ""}]
        for bad in ("1.80x [L4..02_dscr]", "1.80x [.L4.02_dscr]", "1.80x [L4.02_dscr.]"):
            problems = handoff.audit(bad, [], calcs)
            self.assertTrue(any("uncited number" in p for p in problems), f"Expected failure for {bad}: {problems}")


if __name__ == "__main__":
    unittest.main()
