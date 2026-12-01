"""Task 63: split loan whole balance from prospectus and C9 missing structure note."""

from __future__ import annotations

import tempfile
import unittest
from decimal import Decimal as D
from pathlib import Path

from crecredit import prospectus
from tests.fixtures.synthetic.make_synthetic_loan import (
    base_loan_fields,
    base_prop_fields,
)
from tests.fixtures.synthetic.rule_c_fixtures import (
    build_multi_month_cache,
    read_calcs,
    run_loan_with_rows,
)

SPLIT_HTML = b"""<html><body>
<h3>LOAN #63: SYNTHETIC TOWER</h3>
<p>The Whole Loan Cut-off Date Balance is $20,000,000 and the sponsor is Apex Holdings LLC.</p>
</body></html>"""


class Task63SplitLoanBalanceTests(unittest.TestCase):
    def test_amortizing_split_loan_uses_prospectus_whole_balance(self):
        lf = base_loan_fields(
            loanStructureCode="PP",
            paymentFrequencyCode="1",
            interestOnlyIndicator="false",
            scheduledPrincipalAmount="10000",
            originalAmortizationTermNumber="360",
            reportPeriodEndScheduledLoanBalanceAmount="10000000",
            scheduledPrincipalBalanceSecuritizationAmount="10500000",
            totalScheduledPrincipalInterestDueAmount="50000",
        )
        prop = base_prop_fields(
            1,
            mostRecentNetOperatingIncomeAmount="1800000",
            mostRecentDebtServiceAmount="1200000",
            mostRecentValuationAmount="30000000",
        )
        filings_spec = [
            ("0008880630-26-000003", "2026-10-13", "2026-10-31", [("63", lf, [prop])]),
            ("0008880630-26-000002", "2026-09-13", "2026-09-30", [("63", lf, [prop])]),
            ("0008880630-26-000001", "2026-08-13", "2026-08-31", [("63", lf, [prop])]),
        ]
        lines = prospectus.flatten(SPLIT_HTML)
        quote_line_idx = next(i + 1 for i, l in enumerate(lines) if "20,000,000" in l)
        quote_text = lines[quote_line_idx - 1]
        rows_payload = {
            "mode": "loan",
            "asset": "63",
            "rows": [
                {
                    "id": "L63_whole_cutoff_balance",
                    "field": "whole_cutoff_balance",
                    "passage_id": "P1",
                    "file": "sources/prospectus/lines.txt",
                    "lines_ref": quote_line_idx,
                    "quote": quote_text,
                    "printed": "20,000,000",
                    "scale": 1,
                    "value": 20000000,
                    "column": None,
                }
            ],
        }
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            cdir = build_multi_month_cache(
                root, "8880630", "Synthetic Trust Split", filings_spec, prospectus_html=SPLIT_HTML
            )
            pf, pc, pfin, wdir = run_loan_with_rows(root, cdir, "8880630", "63", rows_payload)
            self.assertEqual(pf.returncode, 0, pf.stderr)
            self.assertEqual(pc.returncode, 0, pc.stderr)
            self.assertEqual(pfin.returncode, 0, pfin.stderr)
            calcs = read_calcs(wdir)
            self.assertEqual(D(calcs["L63_balance"]["value"]), D("20000000"))
            self.assertEqual(D(calcs["L63_ltv"]["value"]), D("20000000") / D("30000000"))
            self.assertEqual(D(calcs["L63_debt_yield"]["value"]), D("1800000") / D("20000000"))
            self.assertNotEqual(calcs["L63_S1_amount"]["value"], "")


if __name__ == "__main__":
    unittest.main()
