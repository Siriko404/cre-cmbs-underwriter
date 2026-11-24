"""Ported citation cases: parse_printed, whole-token match, annex column, check_rows."""

import unittest
from decimal import Decimal
from pathlib import Path
from tempfile import TemporaryDirectory

from crecredit import cite

LINES = [
    "Phase I Report Date | Phase II Report Date | Engineering Report Date",
    "Loan 6 balance is 12 dollars.",
    "Loan 7 balance is 123 dollars.",
]
FILE = "sources/prospectus/lines.txt"


def make_run_dir(root):
    run_dir = Path(root) / "run"
    (run_dir / "sources" / "prospectus").mkdir(parents=True)
    (run_dir / FILE).write_text("\n".join(LINES) + "\n", encoding="utf-8")
    return run_dir


def text_row(rid, lines_ref, quote, printed=None, value=None,
             scale=None, column=None):
    return {
        "id": rid,
        "kind": "text",
        "file": FILE,
        "lines_ref": lines_ref,
        "quote": quote,
        "printed": printed,
        "scale": scale,
        "value": value,
        "column": column,
    }


class ParsePrintedTests(unittest.TestCase):
    def test_parenthesized_negative(self):
        self.assertEqual(cite.parse_printed("(1,234)"), Decimal("-1234"))

    def test_suffix_x(self):
        self.assertEqual(cite.parse_printed("2.26x"), Decimal("2.26"))

    def test_dollar_and_commas(self):
        self.assertEqual(cite.parse_printed("$132,500,000"), Decimal("132500000"))

    def test_unparseable_raises_value_error(self):
        with self.assertRaises(ValueError):
            cite.parse_printed("not a number")


class CasePathTests(unittest.TestCase):
    def test_resolves_inside_run(self):
        with TemporaryDirectory() as tmp:
            run_dir = make_run_dir(tmp)
            self.assertEqual(
                cite.case_path(run_dir, FILE), run_dir / FILE
            )

    def test_outside_run_raises_verbatim(self):
        with TemporaryDirectory() as tmp:
            run_dir = make_run_dir(tmp)
            for bad in ("../outside.txt", "/etc/passwd", "sources/../../x"):
                with self.subTest(bad=bad):
                    with self.assertRaises(ValueError) as caught:
                        cite.case_path(run_dir, bad)
                    self.assertEqual(str(caught.exception), "path outside run")

    def test_symlink_escape_raises(self):
        with TemporaryDirectory() as tmp:
            run_dir = make_run_dir(tmp)
            outside = Path(tmp) / "outside.txt"
            outside.write_text("secret", encoding="utf-8")
            link = run_dir / "link.txt"
            link.symlink_to(outside)
            with self.assertRaises(ValueError) as caught:
                cite.case_path(run_dir, "link.txt")
            self.assertEqual(str(caught.exception), "path outside run")


class WholeTokenTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.run_dir = make_run_dir(tmp.name)

    def test_whole_token_kept(self):
        row = text_row("T", 2, "Loan 6 balance is 12 dollars.",
                       printed="12", value=Decimal(12), scale=1)
        self.assertEqual(cite.check_text(row, self.run_dir), (True, ""))

    def test_12_not_found_inside_123(self):
        row = text_row("T", 3, "Loan 7 balance is 123 dollars.",
                       printed="12", value=Decimal(12), scale=1)
        self.assertEqual(cite.check_text(row, self.run_dir),
                         (False, "printed not in quote"))


class AnnexColumnTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.run_dir = make_run_dir(tmp.name)

    def test_valid_column_kept(self):
        row = text_row("T", 2, "Loan 6 balance is 12 dollars.",
                       column="Phase I Report Date")
        self.assertEqual(cite.check_text(row, self.run_dir), (True, ""))

    def test_invalid_column_rejected(self):
        row = text_row("T", 2, "Loan 6 balance is 12 dollars.",
                       column="Bogus Report Date")
        self.assertEqual(cite.check_text(row, self.run_dir),
                         (False, "column not valid"))


class CheckRowsTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.run_dir = make_run_dir(tmp.name)

    def test_duplicate_id_rejected_verbatim(self):
        rows = [
            {"id": "N", "kind": "note", "value": None,
             "text": "a", "refs": []},
            {"id": "N", "kind": "note", "value": None,
             "text": "b", "refs": []},
        ]
        kept, rejected = cite.check_rows(rows, self.run_dir)
        self.assertEqual(kept, [])
        self.assertEqual([reason for _, reason in rejected],
                         ["duplicate id", "duplicate id"])

    def test_removed_kinds_are_unknown(self):
        rows = [
            {"id": "XB", "kind": "xbrl", "value": None},
            {"id": "IR", "kind": "derived_irr", "value": Decimal(1)},
            {"id": "NP", "kind": "derived_npv", "value": Decimal(1)},
        ]
        kept, rejected = cite.check_rows(rows, self.run_dir)
        self.assertEqual(kept, [])
        self.assertEqual([reason for _, reason in rejected],
                         ["unknown kind"] * 3)

    def test_derived_recomputes_from_inputs(self):
        left = text_row("A", 2, "Loan 6 balance is 12 dollars.",
                        printed="12", value=Decimal(12), scale=1)
        right = text_row("B", 2, "Loan 6 balance is 12 dollars.",
                         printed="12", value=Decimal(12), scale=1)
        good = {"id": "D", "kind": "derived", "value": Decimal(24),
                "inputs": ["A", "B"], "formula": "A + B", "tol": 0}
        bad = {"id": "E", "kind": "derived", "value": Decimal(25),
               "inputs": ["A", "B"], "formula": "A + B", "tol": 0}
        kept, rejected = cite.check_rows([left, right, good, bad], self.run_dir)
        self.assertEqual([row["id"] for row in kept], ["A", "B", "D"])
        self.assertEqual([row["id"] for row, _ in rejected], ["E"])


if __name__ == "__main__":
    unittest.main()
