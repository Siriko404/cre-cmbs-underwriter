"""Task 75: reader/display defects — occupancy blank reason and sponsor vs property name."""

from __future__ import annotations

import re
import tempfile
import unittest
from pathlib import Path

from crecredit import prospectus
from tests.fixtures.synthetic.make_synthetic_loan import (
    base_loan_fields,
    base_prop_fields,
    build_cache,
    run_loan_cli,
)
from tests.fixtures.synthetic.rule_c_fixtures import (
    build_multi_month_cache,
    read_calcs,
    read_handoff,
    run_loan_with_rows,
)

ANNEX_PROP_BEFORE_SPONSOR = b"""<html><body>
<h3>Annex A-1</h3>
<table>
<tr><th>Loan ID</th><th>Seq</th><th>Originator</th><th>Property</th><th>City</th><th>State</th><th>Type</th><th>Sponsor</th></tr>
<tr><td>75</td><td>1</td><td>SYN</td><td>Harbor Tower</td><td>Boston</td><td>MA</td><td>Office</td><td>Northstar Capital Group</td></tr>
</table>
</body></html>"""


class Task75ReaderDisplayDefectsTests(unittest.TestCase):
    def test_occupancy_blank_never_prints_property_noi_missing(self):
        lf = base_loan_fields(paymentFrequencyCode="1")
        prop = base_prop_fields(
            1,
            mostRecentDebtServiceCoverageCode="F",
            mostRecentNetOperatingIncomeAmount=None,
            mostRecentDebtServiceAmount=None,
            mostRecentFinancialsStartDate=None,
            mostRecentFinancialsEndDate=None,
            mostRecentPhysicalOccupancyPercentage=None,
        )
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            cdir = build_cache(
                root, "8880750", "Synthetic Trust OccReason75",
                [("75", lf, [prop])], acc_prefix="0008880750",
            )
            pf, pc, pfin, wdir = run_loan_cli(root, cdir, "8880750", "75")
            self.assertEqual(pfin.returncode, 0, pfin.stderr)
            calcs = read_calcs(wdir)
            self.assertEqual(calcs["L75_occupancy"]["value"], "")
            self.assertNotIn("property NOI missing", calcs["L75_occupancy"]["note"])
            self.assertEqual(calcs["L75_occupancy"]["note"], "not computed (occupancy missing)")

    def test_sponsor_not_printed_as_property_name_and_property_name_not_printed_as_sponsor(self):
        lf = base_loan_fields(paymentFrequencyCode="1")
        prop = base_prop_fields(
            1,
            propertyName=None,
            propertyCity="Boston",
            propertyState="MA",
        )
        filings_spec = [
            ("0008880751-26-000003", "2026-10-13", "2026-10-31", [("75", lf, [prop])]),
            ("0008880751-26-000002", "2026-09-13", "2026-09-30", [("75", lf, [prop])]),
            ("0008880751-26-000001", "2026-08-13", "2026-08-31", [("75", lf, [prop])]),
        ]
        lines = prospectus.flatten(ANNEX_PROP_BEFORE_SPONSOR)
        row_idx = next(i + 1 for i, l in enumerate(lines) if "Northstar Capital Group" in l)
        row_text = lines[row_idx - 1]
        # Give a sponsor row where propertyName is absent, and also verify sponsor skips city/state/type
        prop_named = base_prop_fields(
            1,
            propertyName="Harbor Tower",
            propertyCity="Boston",
            propertyState="MA",
        )
        rows_payload = {
            "mode": "loan",
            "asset": "75",
            "rows": [
                {
                    "id": "L75_sponsor",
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
            ],
        }
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            # Case 1: propertyName absent -> Property prints 'not reported', never sponsor
            cdir1 = build_multi_month_cache(
                root / "c1", "8880751", "Synthetic Trust NoPropName75",
                filings_spec, prospectus_html=ANNEX_PROP_BEFORE_SPONSOR,
            )
            pf, pc, pfin, wdir1 = run_loan_with_rows(root / "w1", cdir1, "8880751", "75", rows_payload)
            self.assertEqual(pfin.returncode, 0, pfin.stderr)
            md1 = read_handoff(wdir1)
            prop_match = re.search(r"^\| Property \| (.+?) \|$", md1, re.MULTILINE)
            self.assertIsNotNone(prop_match)
            self.assertEqual(prop_match.group(1).strip(), "not reported")

            # Case 2: propertyName present in XML and at cell index 3 of annex -> Sponsor skips property/city/state/type
            filings_spec2 = [
                ("0008880752-26-000003", "2026-10-13", "2026-10-31", [("75", lf, [prop_named])]),
                ("0008880752-26-000002", "2026-09-13", "2026-09-30", [("75", lf, [prop_named])]),
                ("0008880752-26-000001", "2026-08-13", "2026-08-31", [("75", lf, [prop_named])]),
            ]
            cdir2 = build_multi_month_cache(
                root / "c2", "8880752", "Synthetic Trust NamedProp75",
                filings_spec2, prospectus_html=ANNEX_PROP_BEFORE_SPONSOR,
            )
            pf2, pc2, pfin2, wdir2 = run_loan_with_rows(root / "w2", cdir2, "8880752", "75", rows_payload)
            self.assertEqual(pfin2.returncode, 0, pfin2.stderr)
            md2 = read_handoff(wdir2)
            self.assertIn("| Sponsor | Northstar Capital Group [L75_sponsor] |", md2)


if __name__ == "__main__":
    unittest.main()
