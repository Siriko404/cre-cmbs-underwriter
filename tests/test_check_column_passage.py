"""CHECK judges annex `column` rows against the row's own passage, as FINISH does (task 56)."""

import json
import unittest
from pathlib import Path

from crecredit import check_steps, cite
from tests.helpers import temp_workdir
from tests.test_check import _make_loan_run

FILE = "sources/prospectus/lines.txt"
HEADER = ("# | Phase I Report Date | Phase II Report Date | "
          "Engineering Report Date | # of Properties")
ROW = "6 | 2026-01-01 | NAP | NAP | 1"


def _annex_run(tmp, quote):
    rows = {"mode": "loan", "asset": "6", "rows": [
        {"id": "L6_phase1", "field": "phase1", "passage_id": "P1", "file": FILE,
         "lines_ref": 3, "quote": quote, "printed": None, "scale": None,
         "value": None, "column": "Phase I Report Date"},
    ]}
    run = _make_loan_run(tmp, rows)
    (run / FILE).write_text(
        "Loan 6 balance is 12 dollars.\n" + HEADER + "\n" + ROW + "\n", encoding="utf-8")
    (run / "passages.md").write_text(
        "## P1 (file: {0}, lines 2-3)\n2: {1}\n3: {2}\n".format(FILE, HEADER, ROW),
        encoding="utf-8")
    return run


class CheckColumnPassageTests(unittest.TestCase):
    def test_cell_only_quote_rejected_like_finish(self):
        with temp_workdir() as tmp:
            run = _annex_run(tmp, "2026-01-01")
            check_steps.run()
            checked = json.loads((run / "checked.json").read_text())
            self.assertNotIn("L6_phase1", checked["kept"])
            self.assertIn("L6_phase1", [s["id"] for s in checked["set_aside"]])
            finish_row = dict(json.loads((run / "rows.json").read_text())["rows"][0], kind="text")
            self.assertEqual(cite.check_text(finish_row, run), (False, "column not valid"))

    def test_whole_annex_row_kept(self):
        with temp_workdir() as tmp:
            run = _annex_run(tmp, ROW)
            check_steps.run()
            checked = json.loads((run / "checked.json").read_text())
            self.assertIn("L6_phase1", checked["kept"])


if __name__ == "__main__":
    unittest.main()
