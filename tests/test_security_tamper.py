"""SEC-01: path confinement on all three row kinds and one-digit tamper rejection."""

import unittest
from decimal import Decimal
from pathlib import Path
from tempfile import TemporaryDirectory

from crecredit import cite
from tests.evidence import write_evidence
from tests.fixtures.synthetic.make_xlsx import write_xlsx

BAD_PATHS = ["../../etc/passwd", "/etc/passwd", "sources/../../x"]
SHEET = "Table 1.1.1"
LINES = [
    "Loan 6 balance is $132,600,000.",
    "Loan 7 balance is $132,500,000.",
]


def valid_rows():
    return {
        "xml": {
            "id": "X", "kind": "xml", "file": "sources/oct.xml",
            "asset_number": "1", "level": "loan",
            "element": "loanNumber", "raw_text": "1200000",
            "value": Decimal("1200000"), "scale": 1,
        },
        "cell": {
            "id": "C", "kind": "cell", "file": "sources/book.xlsx",
            "sheet": SHEET, "cell": "B3", "row_label": "Balance",
            "column_header": "Oct-24", "printed": "1200000",
            "value": Decimal("1200000"), "scale": 1,
            "reliability": "a", "reliability_cell": "C3",
            "suppressed": False,
        },
        "text": {
            "id": "T", "kind": "text", "file": "sources/prospectus/lines.txt",
            "lines_ref": 1, "quote": "Loan 6 balance is $132,600,000.",
            "printed": "$132,600,000", "scale": 1,
            "value": Decimal("132600000"), "column": None,
        },
    }


def tampered_rows():
    rows = valid_rows()
    rows["xml"] = dict(rows["xml"], id="XB", raw_text="1200001")
    rows["cell"] = dict(rows["cell"], id="CB", printed="1200001")
    rows["text"] = dict(
        rows["text"], id="TB", quote="Loan 6 balance is $132,500,000.",
        printed="$132,500,000", value=Decimal("132500000"),
    )
    return rows


def traversal_results(checkers, rows, run_dir):
    results = []
    for kind in ("xml", "cell", "text"):
        for bad in BAD_PATHS:
            row = dict(rows[kind], file=bad)
            results.append((kind, bad, checkers[kind](row, run_dir)))
    return results


class SecurityTamperTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.run_dir = Path(tmp.name) / "run"
        (self.run_dir / "sources" / "prospectus").mkdir(parents=True)
        (self.run_dir / "sources" / "oct.xml").write_text(
            '<?xml version="1.0"?><root><asset>'
            '<assetNumber>1</assetNumber><loanNumber>1200000</loanNumber>'
            '</asset></root>\n',
            encoding="utf-8",
        )
        write_xlsx(
            self.run_dir / "sources" / "book.xlsx",
            {SHEET: {"B2": "Oct-24", "A3": "Balance",
                     "B3": "1200000", "C3": "a"}},
            {SHEET: "A3"},
        )
        (self.run_dir / "sources" / "prospectus" / "lines.txt").write_text(
            "\n".join(LINES) + "\n", encoding="utf-8"
        )

    def test_traversal_blocked_on_all_three_kinds(self):
        checkers = {"xml": cite.check_xml, "cell": cite.check_cell,
                    "text": cite.check_text}
        results = traversal_results(checkers, valid_rows(), self.run_dir)
        self.assertEqual(len(results), 9)
        for kind, bad, verdict in results:
            with self.subTest(kind=kind, file=bad):
                self.assertEqual(verdict, (False, "path outside run"))

    def test_valid_rows_kept(self):
        kept, rejected = cite.check_rows(list(valid_rows().values()), self.run_dir)
        self.assertEqual([row["id"] for row in kept], ["X", "C", "T"])
        self.assertEqual(rejected, [])

    def test_one_digit_tamper_rejected(self):
        kept, rejected = cite.check_rows(
            list(tampered_rows().values()), self.run_dir
        )
        self.assertEqual(kept, [])
        self.assertEqual([row["id"] for row, _ in rejected], ["XB", "CB", "TB"])

    def test_evidence(self):
        checkers = {"xml": cite.check_xml, "cell": cite.check_cell,
                    "text": cite.check_text}
        blocked = sum(
            1 for _, _, verdict in traversal_results(
                checkers, valid_rows(), self.run_dir
            )
            if verdict == (False, "path outside run")
        )
        _, rejected = cite.check_rows(
            list(tampered_rows().values()), self.run_dir
        )
        tamper_rejected = sum(1 for _, reason in rejected if reason)
        self.assertEqual(blocked, 9)
        self.assertEqual(tamper_rejected, 3)
        write_evidence("sec01_security_tamper", {
            "traversal_blocked": blocked,
            "traversal_total": 9,
            "tamper_rejected": tamper_rejected,
            "tamper_total": 3,
        })


if __name__ == "__main__":
    unittest.main()
