"""Task 78: prospectus extraction (alphanumeric IDs, titled whole-loan tables, multi-page Annex A) and cite column verification with prefix columns."""

from __future__ import annotations

import tempfile
import unittest
from decimal import Decimal
from pathlib import Path

from crecredit import cite, prospectus


ALPHANUM_PROSPECTUS_HTML = b"""<html><body>
<h2>THE WHOLE LOANS</h2>
<table>
<tr><th>Loan No.</th><th>Property Name</th><th>Trust Balance</th><th>Cut-off Date Balance</th></tr>
<tr><td>2A (1)</td><td>Harbor Logistics Center</td><td>$30,000,000</td><td>$75,000,000</td></tr>
</table>

<h2>DESCRIPTION OF THE TOP TEN MORTGAGE LOANS</h2>
<h3>Mortgage Loan No. 2A &mdash; Harbor Logistics Center</h3>
<p>The Harbor Logistics Center Whole Loan has a Cut-off Date Balance of $75,000,000.</p>
<h3>Mortgage Loan No. 3 &mdash; Next Property</h3>
<p>Other loan.</p>

<h2>ANNEX A-1</h2>
<table>
<tr><th>Seq.</th><th>Mortgage Loan No. (1)</th><th>Originator</th><th>Property Name</th><th>City</th><th>Phase I Report Date</th><th>Whole Loan Cut-off Date Balance</th></tr>
<tr><td>1</td><td>1</td><td>SYN</td><td>Alpha Tower</td><td>Chicago</td><td>01/15/2026</td><td>$50,000,000</td></tr>
</table>
<p>ANNEX A-1 &mdash; CERTAIN CHARACTERISTICS OF THE MORTGAGE LOANS (CONTINUED)</p>
<p>Page A-1-2</p>
<table>
<tr><td>2</td><td>2A&#8225;</td><td>SYN</td><td>Harbor Logistics Center</td><td>Seattle</td><td>02/20/2026</td><td>$75,000,000</td></tr>
</table>
</body></html>"""


class Task78ProspectusAndCiteRobustnessTests(unittest.TestCase):
    def test_alphanumeric_asset_summary_titled_whole_loan_and_multipage_annex(self):
        lines = prospectus.flatten(ALPHANUM_PROSPECTUS_HTML)
        text = prospectus.cut(lines, "2A")
        self.assertNotIn("no summary section found for loan 2A", text)
        self.assertNotIn("no annex row found for loan 2A", text)
        self.assertIn("Mortgage Loan No. 2A", text)
        self.assertIn("Harbor Logistics Center | $30,000,000 | $75,000,000", text)
        self.assertIn("Harbor Logistics Center | Seattle | 02/20/2026 | $75,000,000", text)

    def test_cite_column_check_supports_leading_seq_prefix_column(self):
        lines = prospectus.flatten(ALPHANUM_PROSPECTUS_HTML)
        passages = prospectus.cut(lines, "2A")
        row_idx = next(
            i + 1 for i, ln in enumerate(lines)
            if "Harbor Logistics Center" in ln and "02/20/2026" in ln
        )
        quote = lines[row_idx - 1]
        # Find the P# containing row_idx
        pid = None
        for ln in passages.splitlines():
            if ln.startswith("## P"):
                pid = ln.split()[1]
            elif ln.startswith(f"{row_idx}: "):
                break
        self.assertIsNotNone(pid)
        with tempfile.TemporaryDirectory() as td:
            run_dir = Path(td)
            p = run_dir / "sources" / "prospectus" / "lines.txt"
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text("\n".join(lines) + "\n", encoding="utf-8")
            (run_dir / "passages.md").write_text(passages, encoding="utf-8")
            row = {
                "id": "L2A_phase1",
                "kind": "text",
                "passage_id": pid,
                "file": "sources/prospectus/lines.txt",
                "lines_ref": row_idx,
                "quote": quote,
                "printed": None,
                "scale": None,
                "value": None,
                "column": "Phase I Report Date",
            }
            ok, reason = cite.check_text(row, run_dir)
            self.assertTrue(ok, reason)


if __name__ == "__main__":
    unittest.main()
