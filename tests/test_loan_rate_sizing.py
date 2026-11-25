"""Loan mode current-rate row: sizing runs and loan/watch agree (Task 33)."""

from __future__ import annotations

import contextlib
import hashlib
import io
import json
import unittest
from decimal import Decimal
from pathlib import Path

from crecredit import fetch_steps, check_steps, paths

from tests.helpers import temp_workdir
from tests.test_finish_loan import (
    ACC3,
    CIK,
    NOW,
    cache_env,
    copy_cache,
    invoke_finish,
    prepare_loan,
    read_calcs,
)


def prepare_watch():
    """Run the watch chain on the current workdir and return its run dir."""
    with contextlib.redirect_stdout(io.StringIO()):
        fetch_steps.run(
            ["watch", CIK, "--loans", "6", "--offline"], now=NOW
        )
        check_steps.run()
    return paths.run_dir()


def drop_rate_element(cache: Path) -> None:
    """Remove the rate element from the latest cached XML, keeping its hash valid."""
    xml_path = cache / "trusts" / CIK / (ACC3 + ".xml")
    text = xml_path.read_text(encoding="utf-8")
    needle = (
        "<reportPeriodInterestRatePercentage>0.05"
        "</reportPeriodInterestRatePercentage>\n"
    )
    assert needle in text, "rate element missing from fixture"
    text = text.replace(needle, "", 1)
    xml_path.write_text(text, encoding="utf-8")
    index_path = cache / "index.json"
    index = json.loads(index_path.read_text(encoding="utf-8"))
    rel = xml_path.relative_to(cache).as_posix()
    index["sha256"][rel] = hashlib.sha256(text.encode("utf-8")).hexdigest()
    index_path.write_text(json.dumps(index), encoding="utf-8")


class LoanRateSizingTests(unittest.TestCase):
    def test_loan_rate_row(self):
        with temp_workdir() as tmp, cache_env():
            run = prepare_loan(tmp)
            code, _, err = invoke_finish()
            self.assertEqual(code, 0, err)
            self.assertTrue((run / "calcs.csv").is_file())
            calcs = read_calcs()

            self.assertIn("L6_rate", calcs, "calcs.csv missing L6_rate")
            rate = calcs["L6_rate"]
            self.assertEqual(rate["unit"], "ratio")
            self.assertNotEqual(rate["value"], "", "L6_rate is not numeric")
            self.assertEqual(Decimal(rate["value"]), Decimal("0.05"))
            self.assertEqual(
                rate["inputs"], "L6_reportPeriodInterestRatePercentage"
            )
            self.assertEqual(
                rate["formula"], "L6_reportPeriodInterestRatePercentage"
            )

            for row_id in (
                "L6_S1_amount", "L6_S2_amount",
                "L6_rate_p100_dscr", "L6_rate_p200_dscr",
            ):
                row = calcs[row_id]
                self.assertNotEqual(row["value"], "", row_id + " is not numeric")
                self.assertEqual(row["note"], "", row_id + " carries a note")

    def test_loan_watch_same_verdict(self):
        with temp_workdir() as tmp, cache_env():
            prepare_loan(tmp)
            code, _, err = invoke_finish()
            self.assertEqual(code, 0, err)
            loan = read_calcs()

            prepare_watch()
            code, _, err = invoke_finish()
            self.assertEqual(code, 0, err)
            watch = read_calcs()

            self.assertEqual(
                loan["L6_rule_line"]["value"], watch["L6_rule_line"]["value"]
            )
            self.assertEqual(
                loan["L6_outcome"]["note"], watch["L6_outcome"]["note"]
            )

    def test_rate_missing_still_noted(self):
        with temp_workdir() as tmp:
            cache = copy_cache(tmp)
            drop_rate_element(cache)
            with cache_env(cache):
                run = prepare_loan(tmp, cache)
                code, _, err = invoke_finish()
            self.assertEqual(code, 0, err)
            self.assertTrue((run / "calcs.csv").is_file())
            calcs = read_calcs()
            self.assertNotIn("L6_rate", calcs)
            for row_id in ("L6_S1_amount", "L6_S2_amount"):
                self.assertEqual(
                    calcs[row_id]["note"], "not sized (current rate missing)"
                )
            for row_id in ("L6_rate_p100_dscr", "L6_rate_p200_dscr"):
                self.assertEqual(
                    calcs[row_id]["note"], "not computed (interest rate missing)"
                )


if __name__ == "__main__":
    unittest.main()
