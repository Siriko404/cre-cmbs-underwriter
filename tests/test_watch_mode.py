"""WCH-01: multi-month watch FINISH outputs and fallback controls."""

from __future__ import annotations

import contextlib
import csv
import io
import json
import os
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
    policy,
)
from tests.evidence import write_evidence
from tests.fixtures.watch import make_watch
from tests.helpers import temp_workdir

NOW = datetime(2026, 11, 20, 12, 0, 0, tzinfo=timezone.utc)
FLAGS = tuple(range(1, 8))


@contextlib.contextmanager
def cache_env(cache: Path):
    key = "CRE_CREDIT_CACHE"
    previous = os.environ.get(key)
    os.environ[key] = str(cache)
    try:
        yield
    finally:
        if previous is None:
            os.environ.pop(key, None)
        else:
            os.environ[key] = previous


def prepare_watch(tmp, months=make_watch.MONTHS, requested=3, split=False,
                  cached_rows=True):
    cache = make_watch.make_cache(
        Path(tmp) / "cache", months=months, split=split,
        cached_rows=cached_rows,
    )
    with cache_env(cache), contextlib.redirect_stdout(io.StringIO()):
        fetch_steps.run([
            "watch", make_watch.CIK, "--loans", "6,7", "--months",
            str(requested), "--offline",
        ], now=NOW)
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


def read_calcs(run):
    with open(run / "calcs.csv", newline="", encoding="utf-8") as fh:
        return {row["id"]: row for row in csv.DictReader(fh)}


def expected_flags(asset, month):
    return tuple(
        number for number in FLAGS
        if (asset, month, number) == ("6", "202609", 3)
    )


def assert_exact_flags(test, calcs, months):
    for asset in make_watch.ASSETS:
        for month in months:
            raised = tuple(
                number for number in FLAGS
                if calcs["L{0}_F{1}_M{2}".format(asset, number, month)]["note"]
                == "raised"
            )
            test.assertEqual(raised, expected_flags(asset, month))
            for number in FLAGS:
                row = calcs["L{0}_F{1}_M{2}".format(asset, number, month)]
                test.assertEqual(row["policy_line"], "F{0}".format(number))
                test.assertEqual(row["value"], "")


def assert_exact_changes(test, calcs, months):
    for asset in make_watch.ASSETS:
        for index, month in enumerate(months):
            for number in FLAGS:
                row = calcs[
                    "L{0}_F{1}_changed_M{2}".format(asset, number, month)
                ]
                expected = "not reported" if index == 0 else (
                    "changed" if (asset, month, number) == ("6", month, 3)
                    else "unchanged"
                )
                test.assertEqual(row["note"], expected)
                test.assertEqual(row["policy_line"], "F{0}".format(number))
                test.assertEqual(row["value"], "")


class WatchModeTests(unittest.TestCase):
    def test_f3_raised_then_cleared(self):
        with temp_workdir() as tmp:
            run = prepare_watch(tmp)
            code, out, err = invoke_finish()
            self.assertEqual(code, 0, err)
            calcs = read_calcs(run)
            self.assertEqual(calcs["L6_F3_M202608"]["note"], "not raised")
            self.assertEqual(calcs["L6_F3_M202609"]["note"], "raised")
            self.assertEqual(calcs["L6_F3_M202610"]["note"], "not raised")
            self.assertEqual(calcs["L6_F3_changed_M202609"]["note"], "changed")
            self.assertEqual(calcs["L6_F3_changed_M202610"]["note"], "changed")
            assert_exact_flags(self, calcs, make_watch.MONTHS)
            assert_exact_changes(self, calcs, make_watch.MONTHS)
            self.assertEqual(calcs["L6_outcome"]["note"], "renew / refinance as proposed")
            self.assertEqual(calcs["L6_rule_line"]["value"], "7")
            self.assertIn(
                "verdict L6: renew / refinance as proposed (rule line 7)\n", out
            )
            page = (run / "handoff.md").read_text(encoding="utf-8")
            self.assertEqual(handoff.audit(
                page, csv_writer.read_data(run / "data.csv"),
                csv_writer.read_calcs(run / "calcs.csv"),
            ), [])
            for section in (
                "## Monitoring", "## Flag Legend", "## Limits & Fallbacks",
            ):
                self.assertIn(section, page)
            self.assertEqual(page.count("| L6 | M"), 3)
            self.assertEqual(page.count("| L7 | M"), 3)

    def test_first_month_not_reported(self):
        with temp_workdir() as tmp:
            run = prepare_watch(tmp)
            code, _, err = invoke_finish()
            self.assertEqual(code, 0, err)
            calcs = read_calcs(run)
            for asset in make_watch.ASSETS:
                for number in FLAGS:
                    row = calcs[
                        "L{0}_F{1}_changed_M202608".format(asset, number)
                    ]
                    self.assertEqual(row["note"], "not reported")
                    self.assertEqual(row["value"], "")
            page = (run / "handoff.md").read_text(encoding="utf-8")
            first_rows = [
                line for line in page.splitlines()
                if line.startswith("| L") and "M202608" in line
            ]
            self.assertEqual(len(first_rows), 2)
            self.assertTrue(all("not reported" in line for line in first_rows))

    def test_two_month_fallback_note(self):
        months = make_watch.MONTHS[1:]
        with temp_workdir() as tmp:
            run = prepare_watch(
                tmp, months=months, split=True, cached_rows=False,
            )
            code, out, err = invoke_finish()
            self.assertEqual(code, 0, err)
            calcs = read_calcs(run)
            fallbacks = {
                row_id for row_id, row in calcs.items()
                if row["policy_line"] == "fallback"
            }
            self.assertEqual(fallbacks, {
                "run_fallback_fewer_filings", "L6_fallback_watch_rows",
            })
            for row_id in fallbacks:
                self.assertEqual(calcs[row_id]["value"], "")
            self.assertIn("fallbacks: 2\n", out)
            page = (run / "handoff.md").read_text(encoding="utf-8")
            limits = page.split("## Limits & Fallbacks", 1)[1]
            self.assertIn("run_fallback_fewer_filings", limits)
            self.assertIn("L6_fallback_watch_rows", limits)
            assert_exact_flags(self, calcs, months)
            assert_exact_changes(self, calcs, months)
            write_evidence("wch01_watch_mode", {
                "flags_exact": True,
                "changed_exact": True,
                "fallback_notes": len(fallbacks),
            })

    def test_missing_split_rows_fallback(self):
        with temp_workdir() as tmp:
            run = prepare_watch(tmp, split=True, cached_rows=False)
            code, _, err = invoke_finish()
            self.assertEqual(code, 0, err)
            calcs = read_calcs(run)
            fallback = calcs["L6_fallback_watch_rows"]
            self.assertEqual(fallback["policy_line"], "fallback")
            self.assertEqual(fallback["value"], "")
            self.assertIn("watch_rows", fallback["note"])
            self.assertNotIn("L7_fallback_watch_rows", calcs)
            for month in make_watch.MONTHS:
                balance = calcs["L6_balance_M" + month]
                self.assertEqual(balance["value"], "")
                self.assertTrue(balance["note"].startswith("not computed ("))
            page = (run / "handoff.md").read_text(encoding="utf-8")
            self.assertIn(
                "L6_fallback_watch_rows",
                page.split("## Limits & Fallbacks", 1)[1],
            )

    def test_runs_archive_never_read(self):
        with temp_workdir() as tmp:
            run = prepare_watch(tmp, split=True, cached_rows=True)
            code, _, err = invoke_finish()
            self.assertEqual(code, 0, err)
            before_calcs = (run / "calcs.csv").read_bytes()
            before_page = (run / "handoff.md").read_bytes()
            self.assertEqual(
                read_calcs(run)["L6_balance_M202610"]["value"], "20000000"
            )
            decoy = (
                Path(tmp) / "runs" / "1999-01-01_000000Z_watch_9999999" /
                "sources" / "rows" / "rows_L6.json"
            )
            decoy.parent.mkdir(parents=True)
            decoy.write_text(json.dumps({
                "mode": "loan",
                "asset": "6",
                "rows": [{
                    "id": "L6_whole_cutoff_balance",
                    "value": 999999999,
                    "quote": "Whole loan balance 999999999.",
                    "printed": "999999999",
                    "scale": 1,
                }],
            }), encoding="utf-8")
            code, _, err = invoke_finish()
            self.assertEqual(code, 0, err)
            self.assertEqual((run / "calcs.csv").read_bytes(), before_calcs)
            self.assertEqual((run / "handoff.md").read_bytes(), before_page)
            (run / "sources" / "rows" / "rows_L6.json").unlink()
            code, _, err = invoke_finish()
            self.assertEqual(code, 0, err)
            calcs = read_calcs(run)
            self.assertIn("L6_fallback_watch_rows", calcs)
            self.assertEqual(calcs["L6_balance_M202610"]["value"], "")
            self.assertNotEqual(
                calcs["L6_balance_M202610"]["value"], "999999999"
            )


if __name__ == "__main__":
    unittest.main()
