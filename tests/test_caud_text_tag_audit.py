"""C-AUD: numbers before text-only tags fail unless registered or verbatim row text."""

import unittest

from crecredit import handoff


class TextTagAuditTests(unittest.TestCase):
    def test_number_before_text_only_tag_fails(self):
        calcs = [
            {"id": "L6_outcome", "value": "", "note": "renew / refinance as proposed"},
            {"id": "L6_split", "value": "", "note": "whole loan"},
            {"id": "L6_ltv_date", "value": "", "note": "2026-06-30"},
        ]
        for line in (
            "Balance 999999 [L6_outcome]",
            "Leverage 42.5% [L6_split]",
            "Count 77 [L6_ltv_date]",
        ):
            problems = handoff.audit(line, [], calcs)
            self.assertTrue(
                any("uncited number" in p for p in problems),
                f"Expected uncited number for {line!r}, got {problems}",
            )

    def test_registered_non_figures_and_verbatim_row_text_pass(self):
        data = [
            {
                "id": "L6_P0_propertyName", "value": "", "class": "filed",
                "source": "sources/abs/a.xml", "locator": "asset=6/P0/propertyName@202610",
                "quote": "100 Main Tower",
            },
            {
                "id": "L6_P0_mostRecentDebtServiceCoverageCode", "value": "", "class": "filed",
                "source": "sources/abs/a.xml",
                "locator": "asset=6/P0/mostRecentDebtServiceCoverageCode@202610",
                "quote": "W",
            },
        ]
        calcs = [
            {"id": "L6_annualization", "value": "", "note": "period (9 months; ratio = 0.75)"},
        ]
        lines = [
            "Property: 100 Main Tower [L6_P0_propertyName]",
            "Basis: period (9 months; ratio = 0.75) [L6_annualization]",
            'DSCR code: "Worst Case" - Not all properties received financial statements, servicer allocates 100% of debt service to all properties where financial statements are received. [L6_P0_mostRecentDebtServiceCoverageCode]',
            "Reference: 12 CFR 34 rule line 7 Table 1.1.1 -10% +50 bp 2026-10-31",
        ]
        for line in lines:
            self.assertEqual(handoff.audit(line, data, calcs), [], line)


if __name__ == "__main__":
    unittest.main()
