"""HTML prospectus flattening and per-loan passage cutting."""

import re
import unittest
from pathlib import Path
from unittest import mock

from crecredit import prospectus

FIXTURES = Path(__file__).resolve().parent / "fixtures" / "prospectus"


def flatten_fixture(name):
    return prospectus.flatten((FIXTURES / name).read_bytes())


def passage_body(text, number):
    marker = "## P{0} ".format(number)
    start = text.index(marker)
    end = text.find("## P", start + len(marker))
    block = text[start:] if end == -1 else text[start:end]
    return [line for line in block.splitlines()[1:] if re.match(r"^\d+: ", line)]


class FlattenTests(unittest.TestCase):
    def test_flatten_table_rows(self):
        self.assertEqual(
            prospectus.flatten(b"<tr><td>6</td><td>Office</td></tr>"),
            ["6 | Office"],
        )

    def test_deterministic(self):
        data = (FIXTURES / "mini_424b2.html").read_bytes()
        first = prospectus.flatten(data)
        second = prospectus.flatten(data)
        self.assertEqual(first, second)
        self.assertIn("6 | Office | 1,000,000", first)
        self.assertIn("LOAN #6 Summary", first)

    def test_nested_table_flattened_into_row(self):
        html = (
            b"<table><tr><td>6</td><td><table><tr><td>Office</td>"
            b"<td>Tower</td></tr></table></td><td>1,000,000</td></tr></table>"
        )
        self.assertEqual(
            prospectus.flatten(html), ["6 | Office | Tower | 1,000,000"]
        )

    def test_only_pinned_tags_start_lines(self):
        html = b"<blockquote>a</blockquote><span>b</span><p>c</p><section>d</section>"
        self.assertEqual(prospectus.flatten(html), ["a b", "c", "d"])

    def test_script_style_dropped(self):
        html = (
            b"<p>visible</p><script>hidden script</script>"
            b"<style>hidden style</style><p>tail</p>"
        )
        self.assertEqual(prospectus.flatten(html), ["visible", "tail"])


class CutTests(unittest.TestCase):
    def test_cut_own_loan_only(self):
        lines = flatten_fixture("mini_424b2.html")
        text = prospectus.cut(lines, "6")
        self.assertIn("LOAN #6 Summary", text)
        self.assertIn("6 | Office | 1,000,000", text)
        self.assertIn("## P1 (file: sources/prospectus/lines.txt, lines 4-5)", text)
        self.assertIn("## P2 (file: sources/prospectus/lines.txt, lines 11-14)", text)
        self.assertIn("4: LOAN #6 Summary", text)
        self.assertIn("5: Loan 6 is an office property example with an appraised value.", text)
        self.assertEqual(passage_body(text, 2), [
            "11: # | Loan | Type | Amount | Note",
            "14: 6 | Office | 1,000,000",
        ])
        for absent in (
            "LOAN #5 Summary",
            "LOAN #7 Summary",
            "LOAN #16 Summary",
            "5 | Office | 500,000",
            "7 | Retail | 2,000,000",
            "16 | Warehouse | 3,000,000",
        ):
            self.assertNotIn(absent, text)

    def test_caps_truncate(self):
        lines = ["LOAN #6 Summary"] + ["x" * 100] * 250
        lines += ["ANNEX A", "# | A | B | C | D", "6 | 1"]
        text = prospectus.cut(lines, "6")
        passage = text[text.index("## P1"):text.index("## P2")]
        self.assertTrue(
            passage.startswith(
                "## P1 (file: sources/prospectus/lines.txt, lines 1-77)"
            )
        )
        self.assertIn("[truncated: lines 78-251 omitted]", passage)
        body = [line for line in passage.splitlines() if re.match(r"^\d+: ", line)]
        self.assertEqual(len(body), 77)
        self.assertLessEqual(sum(len(line) + 1 for line in body), 8000)

    def test_total_cap(self):
        self.assertEqual(prospectus._MAX_TOTAL_CHARS, 150000)
        lines = ["LOAN #6 Summary", "short line", "ANNEX A", "# | A | B | C | D", "6 | 1"]
        with mock.patch.object(prospectus, "_MAX_TOTAL_CHARS", 80):
            text = prospectus.cut(lines, "6")
        self.assertIn("[truncated:", text)
        self.assertNotIn("1: LOAN #6 Summary", text)

    def test_loan_no_heading(self):
        for heading in ("LOAN #6 Summary", "Loan No. 6 Summary"):
            with self.subTest(heading=heading):
                lines = [
                    heading, "Loan 6 text.", "ANNEX A",
                    "# | A | B | C | D", "6 | 1",
                ]
                text = prospectus.cut(lines, "6")
                self.assertTrue(text.startswith("## P1 ("), text)
                self.assertIn("1: " + heading, text)
                self.assertNotIn("no summary section found", text)

    def test_total_cap_later_passages(self):
        lines = [
            "LOAN #6 Summary", "short", "ANNEX A",
            "# | A | B | C | D", "6 | " + ("y" * 120),
        ]
        with mock.patch.object(prospectus, "_MAX_TOTAL_CHARS", 110):
            text = prospectus.cut(lines, "6")
        start = text.index("## P2 ")
        block = text[start:].splitlines()
        self.assertEqual(len(block), 2, block)
        self.assertEqual(block[1], "[truncated: lines 4-5 omitted]")
        self.assertNotIn("5: 6 |", text)

    def test_custom_file_in_header(self):
        lines = flatten_fixture("mini_424b2.html")
        text = prospectus.cut(lines, "6", file="custom/lines.txt")
        self.assertIn("## P1 (file: custom/lines.txt, lines 4-5)", text)
        self.assertIn("## P2 (file: custom/lines.txt, lines 11-14)", text)

    def test_no_summary_heading(self):
        lines = flatten_fixture("no_summary.html")
        text = prospectus.cut(lines, "6")
        self.assertIn("no summary section found for loan 6", text)
        self.assertIn("6 | Office | 1,000,000", text)
        self.assertNotIn("no annex row found for loan 6", text)

    def test_wrapped_annex_row(self):
        lines = flatten_fixture("wrapped_row.html")
        text = prospectus.cut(lines, "6")
        self.assertIn("6 | Office | 1,000,000", text)
        self.assertIn(" | Main St | 2026-01-01", text)
        self.assertNotIn("7 | Retail | 2,000,000", text)

    def test_annex_header_requires_five_cells(self):
        lines = [
            "LOAN #6 Summary", "text", "ANNEX A",
            "# | Type | Amount", "6 | Office | 1,000,000",
        ]
        text = prospectus.cut(lines, "6")
        self.assertIn("no annex row found for loan 6", text)
        self.assertNotIn("6 | Office | 1,000,000", text)

    def test_annex_header_variants(self):
        for header in (
            "# | A | B | C | D",
            "Loan No. | A | B | C | D",
            "LOAN # | A | B | C | D",
        ):
            lines = [
                "LOAN #6 Summary", "text", "ANNEX A", header,
                "6 | Office | 1,000,000",
            ]
            text = prospectus.cut(lines, "6")
            self.assertIn("6 | Office | 1,000,000", text)
            self.assertNotIn("no annex row found for loan 6", text)

    def test_annex_row_search_bounded_to_table(self):
        lines = [
            "LOAN #6 Summary", "text", "ANNEX A", "# | A | B | C | D",
            "5 | Office | 1 | 2 | 3", "Some Later Table",
            "6 | NotAnAnnexRow | 9 | 9 | 9",
        ]
        text = prospectus.cut(lines, "6")
        self.assertIn("no annex row found for loan 6", text)
        self.assertNotIn("6 | NotAnAnnexRow | 9 | 9 | 9", text)

    def test_annex_start_after_summary_sections(self):
        lines = [
            "ANNEX A (early example)",
            "# | A | B | C | D",
            "6 | Early | 1 | 2 | 3",
            "LOAN #6 Summary",
            "Loan 6 text.",
            "ANNEX A - Property Schedule",
            "# | A | B | C | D",
            "6 | Real | 1 | 2 | 3",
        ]
        text = prospectus.cut(lines, "6")
        self.assertIn("6 | Real | 1 | 2 | 3", text)
        self.assertNotIn("6 | Early | 1 | 2 | 3", text)

    def test_annex_first_layout(self):
        lines = flatten_fixture("annex_first.html")
        text = prospectus.cut(lines, "6")
        self.assertEqual(passage_body(text, 1), [
            "13: Loan #6: Cedar Commons",
            "14: Loan 6 is an office property example with an appraised value.",
            "15: Loan #6: Cedar Commons",
            "16: Loan 6 operating details continue on this page.",
        ])
        self.assertIn("## P2 ", text)
        self.assertEqual(passage_body(text, 2), [
            "3: Loan ID Number | Loan / Property Flag | Property Name | "
            "Balance | City | State",
            "6: 6 | Loan | Cedar Commons | 1,250,000 | Lakeview | OR",
        ])
        for absent in (
            "Loan #5", "Loan 5", "5 | Loan",
            "Loan #7", "Loan 7", "7 | Loan",
            "Loan #16", "Loan 16", "16 | Loan",
        ):
            self.assertNotIn(absent, text)

    def test_header_labels(self):
        for label in (
            "#", "Loan No.", "Loan #", "Loan ID", "Loan ID Number",
            "Loan Number", "Mortgage Loan No.",
        ):
            with self.subTest(label=label):
                lines = [
                    "Loan #6: Example", "text",
                    label + " | A | B | C | D",
                    "6 | Office | 1 | 2 | 3",
                ]
                text = prospectus.cut(lines, "6")
                self.assertIn("6 | Office | 1 | 2 | 3", text)
                self.assertNotIn("no annex row found for loan 6", text)
        lines = [
            "Loan #6: Example", "text",
            "Property Name | A | B | C | D",
            "6 | Office | 1 | 2 | 3",
        ]
        text = prospectus.cut(lines, "6")
        self.assertIn("no annex row found for loan 6", text)
        self.assertNotIn("## P2 ", text)


if __name__ == "__main__":
    unittest.main()
