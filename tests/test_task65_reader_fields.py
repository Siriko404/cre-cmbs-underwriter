"""Task 65: reader checks — no table row dumped in a cell; distinct Strengths & Risks citing row IDs (C11)."""

from __future__ import annotations

import re
import tempfile
import unittest
from pathlib import Path

from crecredit import prospectus
from tests.fixtures.synthetic.make_synthetic_loan import (
    base_loan_fields,
    base_prop_fields,
)
from tests.fixtures.synthetic.rule_c_fixtures import (
    build_multi_month_cache,
    read_handoff,
    run_loan_with_rows,
)

ANNEX_HTML = b"""<html><body>
<h3>Annex A-1</h3>
<table>
<tr><th>Loan ID</th><th>Originator</th><th>Property</th><th>Appraised Value</th><th>Appraisal Date</th><th>Loan Purpose</th><th>Sponsor</th><th>Lockbox</th></tr>
<tr><td>65</td><td>SYN</td><td>Harbor Plaza</td><td>16,000,000</td><td>03/15/2022</td><td>Refinance</td><td>Meridian Realty Partners</td><td>Hard</td></tr>
</table>
</body></html>"""


class Task65ReaderFieldsTests(unittest.TestCase):
    def test_no_table_row_in_any_cell_and_strengths_risks_differ_and_cite_ids(self):
        lf = base_loan_fields(paymentFrequencyCode="1")
        prop = base_prop_fields(1)
        filings_spec = [
            ("0008880650-26-000003", "2026-10-13", "2026-10-31", [("65", lf, [prop])]),
            ("0008880650-26-000002", "2026-09-13", "2026-09-30", [("65", lf, [prop])]),
            ("0008880650-26-000001", "2026-08-13", "2026-08-31", [("65", lf, [prop])]),
        ]
        lines = prospectus.flatten(ANNEX_HTML)
        row_idx = next(i + 1 for i, l in enumerate(lines) if "Meridian Realty Partners" in l)
        row_text = lines[row_idx - 1]
        rows_payload = {
            "mode": "loan",
            "asset": "65",
            "rows": [
                {
                    "id": "L65_sponsor",
                    "field": "sponsor",
                    "passage_id": "P1",
                    "file": "sources/prospectus/lines.txt",
                    "lines_ref": row_idx,
                    "quote": row_text,
                    "printed": None,
                    "scale": None,
                    "value": None,
                    "column": None,
                },
                {
                    "id": "L65_appraisal_date",
                    "field": "appraisal_date",
                    "passage_id": "P1",
                    "file": "sources/prospectus/lines.txt",
                    "lines_ref": row_idx,
                    "quote": row_text,
                    "printed": None,
                    "scale": None,
                    "value": None,
                    "column": None,
                },
            ],
        }
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            cdir = build_multi_month_cache(
                root, "8880650", "Synthetic Trust Reader", filings_spec, prospectus_html=ANNEX_HTML
            )
            pf, pc, pfin, wdir = run_loan_with_rows(root, cdir, "8880650", "65", rows_payload)
            self.assertEqual(pfin.returncode, 0, pfin.stderr)
            md = read_handoff(wdir)

            # 1. No table cell has 3 or more " / " separators
            for line in md.splitlines():
                if line.startswith("|") and line.endswith("|"):
                    cells = [c.strip() for c in line.strip("|").split("|")]
                    for cell in cells:
                        self.assertLess(cell.count(" / "), 3, f"table row dumped in cell: {cell!r}")

            # 2. Sponsor and appraisal date show the extracted fact
            self.assertIn("Meridian Realty Partners [L65_sponsor]", md)
            self.assertIn("03/15/2022 [L65_appraisal_date]", md)

            # 3. | Strengths | and | Risks | exist, differ, and each cites at least one [row_id]
            s_match = re.search(r"^\| Strengths \| (.+?) \|$", md, re.MULTILINE)
            r_match = re.search(r"^\| Risks \| (.+?) \|$", md, re.MULTILINE)
            self.assertIsNotNone(s_match, "Strengths row missing")
            self.assertIsNotNone(r_match, "Risks row missing")
            s_val, r_val = s_match.group(1).strip(), r_match.group(1).strip()
            self.assertNotEqual(s_val, r_val)
            self.assertRegex(s_val, r"\[L65_[A-Za-z0-9_]+\]")
            self.assertRegex(r_val, r"\[L65_[A-Za-z0-9_]+\]")


if __name__ == "__main__":
    unittest.main()
