"""MKT-01 unit half: market FINISH table fidelity and suppression."""

from __future__ import annotations

import contextlib
import csv
import io
import os
import re
import unittest
from datetime import datetime, timezone
from pathlib import Path

from crecredit import (
    check_steps,
    csv_writer,
    failclosed,
    fetch_steps,
    finish_steps,
    handoff,
    paths,
)
from tests.fixtures.synthetic import make_cmhc
from tests.helpers import temp_workdir

NOW = datetime(2026, 11, 20, 12, 0, 0, tzinfo=timezone.utc)
CACHE_MINI = Path(__file__).resolve().parents[1] / "tests" / "fixtures" / "cache_mini"
SECTIONS = (
    "## Summary Highlights",
    "## Table 1.1.1",
    "## Table 1.1.2",
    "## Scope & Source Note",
)


@contextlib.contextmanager
def cache_env():
    key = "CRE_CREDIT_CACHE"
    previous = os.environ.get(key)
    os.environ[key] = str(CACHE_MINI)
    try:
        yield
    finally:
        if previous is None:
            os.environ.pop(key, None)
        else:
            os.environ[key] = previous


def prepare_market():
    with cache_env(), contextlib.redirect_stdout(io.StringIO()):
        fetch_steps.run(["market", "Synthetic City", "--offline"], now=NOW)
        check_steps.run()
    return paths.run_dir()


def invoke_finish():
    out = io.StringIO()
    err = io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        code = failclosed.main_wrapper(
            "finish", lambda: finish_steps.run(NOW), paths.run_dir()
        )
    return code, out.getvalue(), err.getvalue()


def read_csv(path):
    with open(path, newline="", encoding="utf-8") as fh:
        return list(csv.DictReader(fh))


class MarketRenderTests(unittest.TestCase):
    def test_market_tables_complete(self):
        with temp_workdir():
            run = prepare_market()
            code, out, err = invoke_finish()
            self.assertEqual(code, 0, err)
            data_rows = read_csv(run / "data.csv")
            calcs_rows = read_csv(run / "calcs.csv")
            self.assertEqual(calcs_rows, [])
            market_rows = [row for row in data_rows if row["class"] == "market"]
            self.assertEqual(len(market_rows), 100)
            page = (run / "handoff.md").read_text(encoding="utf-8")
            positions = [page.index(section) for section in SECTIONS]
            self.assertEqual(positions, sorted(positions))
            self.assertEqual(page.count("## "), len(SECTIONS))
            self.assertIn("SYNTHETIC TEST FIXTURE - NOT CMHC DATA", page)
            self.assertIn("1,250 CAD [M_112_H12]", page)
            self.assertIn("1,370 CAD [M_112_L12]", page)
            self.assertIn("3.7% [M_111_T12]", page)
            for row in market_rows:
                row_id = row["id"]
                table = row["locator"].split("!", 1)[0]
                section = page.split("## " + table, 1)[1].split("## ", 1)[0]
                self.assertEqual(section.count("[" + row_id + "]"), 1, row_id)
                if row["quote"] == "**":
                    self.assertEqual(row["value"], "")
                    self.assertIn("** [" + row_id + "]", section)
                else:
                    match = re.search(r"\(rel:([a-d])\)$", row["locator"])
                    self.assertIsNotNone(match, row["locator"])
                    self.assertIn(
                        "[{0}] ({1})".format(row_id, match.group(1)), section
                    )
            for zone in make_cmhc.ZONES:
                self.assertIn(zone, page)
            for label in ("Bachelor", "1 Bedroom", "2 Bedroom", "3 Bedroom +"):
                self.assertIn(label, page)
            for period in make_cmhc.PERIODS:
                self.assertIn(period, page)
            self.assertIn("3+ units", page)
            self.assertEqual(handoff.audit(page, data_rows, calcs_rows), [])
            self.assertIn("verdict: none (market exhibit)\n", out)
            self.assertTrue(
                (paths.runs_dir() / "2026-11-20_120000Z_market_synthetic-city").is_dir()
            )

    def test_suppressed_never_in_calcs(self):
        with temp_workdir():
            run = prepare_market()
            code, _, err = invoke_finish()
            self.assertEqual(code, 0, err)
            data_rows = read_csv(run / "data.csv")
            calcs_rows = read_csv(run / "calcs.csv")
            suppressed = {
                row["id"] for row in data_rows
                if row["class"] == "market" and row["quote"] == "**"
            }
            self.assertEqual(len(suppressed), len(make_cmhc.SUPPRESSED))
            self.assertEqual(calcs_rows, [])
            for row in calcs_rows:
                inputs = set(filter(None, row["inputs"].split(";")))
                self.assertEqual(inputs & suppressed, set())
            self.assertEqual(
                (run / "calcs.csv").read_text(encoding="utf-8"),
                "id,value,unit,formula,inputs,policy_line,note\n",
            )


if __name__ == "__main__":
    unittest.main()
