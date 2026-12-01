"""Task 76: 424B2 prospectus & READ coverage for split loans across formats."""

from __future__ import annotations

import unittest
from datetime import date

from crecredit import fetch_steps, prospectus


SPLIT_PROSPECTUS_HTML = b"""<html><body>
<h2>THE WHOLE LOANS</h2>
<table>
<tr><th>Loan No. (1)</th><th>Property Name</th><th>Trust Balance</th><th>Whole Loan Cut-off Date Balance</th></tr>
<tr><td>12 (1)</td><td>Summit Logistics Park</td><td>$45,000,000</td><td>$90,000,000</td></tr>
</table>

<h2>DESCRIPTION OF THE TOP FIFTEEN MORTGAGE LOANS</h2>
<h3>Mortgage Loan No. 12 &mdash; Summit Logistics Park</h3>
<p>The Summit Logistics Park Whole Loan has a Cut-off Date Balance of $90,000,000.</p>
<h3>Mortgage Loan No. 13 &mdash; Next Property</h3>
<p>Other loan.</p>

<h2>ANNEX A-1</h2>
<table>
<tr><th>Seq.</th><th>Mortgage Loan No. (1)</th><th>Originator</th><th>Property Name</th><th>City</th><th>Whole Loan Cut-off Date Balance</th></tr>
<tr><td>1</td><td>1</td><td>SYN</td><td>Alpha Tower</td><td>Chicago</td><td>$50,000,000</td></tr>
</table>
<p>A-1-2</p>
<table>
<tr><td>12</td><td>12</td><td>SYN</td><td>Summit Logistics Park</td><td>Denver</td><td>$90,000,000</td></tr>
</table>
</body></html>"""


class Task76ProspectusSplitCoverageTests(unittest.TestCase):
    def test_cut_surfaces_mortgage_loan_heading_whole_loan_table_and_footnoted_annex(self):
        lines = prospectus.flatten(SPLIT_PROSPECTUS_HTML)
        text = prospectus.cut(lines, "12")
        self.assertNotIn("no summary section found for loan 12", text)
        self.assertNotIn("no annex row found for loan 12", text)
        self.assertIn("Mortgage Loan No. 12", text)
        self.assertIn("$90,000,000", text)
        self.assertIn("Summit Logistics Park | Denver | $90,000,000", text)

    def test_forms_424b2_walks_historical_shards_when_absent_from_recent(self):
        submissions = {
            "filings": {
                "recent": {
                    "accessionNumber": ["0008880760-26-000010"],
                    "form": ["ABS-EE"],
                    "filingDate": ["2026-10-15"],
                    "primaryDocument": ["ex102.xml"],
                },
                "files": [{"name": "CIK0008880760-submissions-001.json"}],
            }
        }
        shard_data = {
            "accessionNumber": ["0008880760-21-000001"],
            "form": ["424B2"],
            "filingDate": ["2021-04-01"],
            "primaryDocument": ["d760424b2.htm"],
        }
        found = fetch_steps._forms_424b2(
            submissions, date(2026, 10, 31), load_shard=lambda name: shard_data
        )
        self.assertEqual(len(found), 1)
        self.assertEqual(found[0]["accession"], "0008880760-21-000001")
        self.assertEqual(found[0]["primary_document"], "d760424b2.htm")

    def test_primary_document_prefers_primary_or_largest_non_xbrl_html(self):
        index = {
            "directory": {
                "item": [
                    {"name": "FilingSummary.htm", "size": "12000"},
                    {"name": "R1.htm", "size": "8000"},
                    {"name": "a_cover.htm", "size": "5000"},
                    {"name": "d760424b2.htm", "size": "6500000"},
                ]
            }
        }
        self.assertEqual(fetch_steps._primary_document(index), "d760424b2.htm")
        self.assertEqual(
            fetch_steps._primary_document(index, preferred="d760424b2.htm"),
            "d760424b2.htm",
        )


if __name__ == "__main__":
    unittest.main()
