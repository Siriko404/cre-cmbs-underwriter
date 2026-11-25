"""FINISH step tests for property mode (Task 17)."""

from __future__ import annotations

import contextlib
import csv
import hashlib
import io
import json
import os
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest import mock

from crecredit import check_steps, csv_writer, failclosed, fetch_steps, finish_steps, handoff, paths
from tests.helpers import temp_workdir

REPO = Path(__file__).resolve().parents[1]
CACHE_MINI = REPO / "tests" / "fixtures" / "cache_mini"
ANSWERS = CACHE_MINI / "properties" / "mini_answers.json"
NOW = datetime(2026, 11, 20, 12, 0, 0, tzinfo=timezone.utc)
PROPERTY_SECTIONS = (
    "## Property & Loan Inputs",
    "## Computed Operating & Credit Measures",
    "## Sensitivities",
    "## Refinance Sizing",
    "## Market Context",
    "## Policy Check & Verdict",
    "## Limits",
)
NON_US_NOTE = (
    "Note: 85% LTV ceiling (12 CFR 34 Subpart D App. A, unverified until R0-2) "
    "is a US supervisory reference applied here as a desk limit, not a {country} "
    "regulatory rule."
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


def read_calcs(run):
    with open(run / "calcs.csv", newline="", encoding="utf-8") as fh:
        return {row["id"]: row for row in csv.DictReader(fh)}


def prepare_property(tmp, overrides=None):
    answers = json.loads(ANSWERS.read_text(encoding="utf-8"))
    answers.update(overrides or {})
    answers_path = Path(tmp) / "answers.json"
    answers_path.write_text(json.dumps({
        "mode": "property", "confirmed": True, "answers": answers,
    }), encoding="utf-8")
    with contextlib.redirect_stdout(io.StringIO()):
        fetch_steps.run(
            ["property", "--answers", str(answers_path), "--offline"], now=NOW
        )
        check_steps.run()
    return paths.run_dir()


def invoke_finish(now=NOW):
    out = io.StringIO()
    err = io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        code = failclosed.main_wrapper(
            "finish", lambda: finish_steps.run(now), paths.run_dir()
        )
    return code, out.getvalue(), err.getvalue()


class FinishPropertyTests(unittest.TestCase):
    def test_property_user_stated_labels(self):
        with temp_workdir() as tmp, cache_env():
            run = prepare_property(tmp)
            code, out, err = invoke_finish()
            self.assertEqual(code, 0, err)
            page = (run / "handoff.md").read_text(encoding="utf-8")
            positions = [page.index(section) for section in PROPERTY_SECTIONS]
            self.assertEqual(positions, sorted(positions))
            self.assertEqual(page.count("## "), len(PROPERTY_SECTIONS))
            self.assertIn("user-stated", page.split("## Property & Loan Inputs", 1)[0])
            self.assertIn(
                "1,000,000 CAD (user-stated) [prop_annual_gross_rent]", page
            )
            self.assertIn("95.0% (user-stated) [prop_occupancy]", page)
            self.assertNotIn("[cited]", page)
            data_rows = csv_writer.read_data(run / "data.csv")
            calc_rows = csv_writer.read_calcs(run / "calcs.csv")
            self.assertEqual(handoff.audit(page, data_rows, calc_rows), [])
            self.assertIn("verdict: refinance with conditions (rule line 6)\n", out)

    def test_audit_failure_exit1(self):
        with temp_workdir() as tmp, cache_env():
            run = prepare_property(tmp)
            original = finish_steps.RENDERERS["property"]

            def bad_renderer(data_rows, calcs_rows, request):
                return original(data_rows, calcs_rows, request) + "\nUncited 999.9.\n"

            with mock.patch.dict(finish_steps.RENDERERS, {"property": bad_renderer}):
                code, out, err = invoke_finish()
            self.assertEqual(code, 1)
            self.assertEqual(out, "")
            self.assertIn("FAILED: ", err)
            self.assertIn("- step: finish\n", (run / "FAILED.md").read_text(encoding="utf-8"))
            for name in failclosed.OUTPUTS:
                self.assertFalse((run / name).exists(), name)

    def test_fallbacks_listed_in_limits(self):
        with temp_workdir() as tmp, cache_env():
            run = prepare_property(tmp)
            checked_path = run / "checked.json"
            checked = json.loads(checked_path.read_text(encoding="utf-8"))
            checked["set_aside"] = [{"id": "L6_phase1", "reason": "quote rejected"}]
            checked_path.write_text(json.dumps(checked), encoding="utf-8")
            code, out, err = invoke_finish()
            self.assertEqual(code, 0, err)
            page = (run / "handoff.md").read_text(encoding="utf-8")
            limits = page.split("## Limits", 1)[1]
            self.assertIn("- Set aside L6_phase1: quote rejected", limits)
            self.assertIn("rows kept: {0}, set aside: 1".format(len(checked["kept"])), out)

    def test_other_income_named(self):
        with temp_workdir() as tmp, cache_env():
            run = prepare_property(tmp, {"annual_other_income": None})
            code, out, err = invoke_finish()
            self.assertEqual(code, 0, err)
            calcs = read_calcs(run)
            self.assertEqual(
                calcs["prop_annual_revenue"]["note"],
                "not computed (other income unknown)",
            )
            page = (run / "handoff.md").read_text(encoding="utf-8")
            self.assertIn(
                "annual_other_income not provided: annual revenue, NOI and dependent "
                "figures not computed.",
                page.split("## Limits", 1)[1],
            )
            self.assertIn("verdict: not completed (data missing) (rule line 3)\n", out)

    def test_non_usd_note(self):
        cases = (
            ({"country": "Canada", "currency": "CAD"}, "Canada", True),
            ({"country": "usa", "currency": "USD"}, "US", False),
            ({"country": "United States", "currency": "EUR"}, "US", True),
        )
        for overrides, country, expected in cases:
            with self.subTest(country=country, currency=overrides["currency"]):
                with temp_workdir() as tmp, cache_env():
                    run = prepare_property(tmp, overrides)
                    code, out, err = invoke_finish()
                    self.assertEqual(code, 0, err)
                    page = (run / "handoff.md").read_text(encoding="utf-8")
                    limits = page.split("## Limits", 1)[1]
                    note = NON_US_NOTE.format(country=country)
                    if expected:
                        self.assertIn(note, limits)
                    else:
                        self.assertNotIn(note, limits)
                        self.assertNotIn("US supervisory reference", limits)

    def test_market_context_scope_and_cmhc_summary(self):
        with temp_workdir() as tmp, cache_env():
            run = prepare_property(tmp)
            code, _, err = invoke_finish()
            self.assertEqual(code, 0, err)
            page = (run / "handoff.md").read_text(encoding="utf-8")
            market = page.split("## Market Context", 1)[1].split("## Policy Check", 1)[0]
            self.assertIn("CMHC Rental Market Survey", market)
            self.assertIn("1 Bedroom", market)
            self.assertIn("2 Bedroom", market)
            self.assertIn("vacancy", market.lower())
            self.assertEqual(handoff.audit(
                page, csv_writer.read_data(run / "data.csv"),
                csv_writer.read_calcs(run / "calcs.csv"),
            ), [])
        with temp_workdir() as tmp, cache_env():
            run = prepare_property(tmp, {"property_type": "office"})
            code, _, err = invoke_finish()
            self.assertEqual(code, 0, err)
            page = (run / "handoff.md").read_text(encoding="utf-8")
            market = page.split("## Market Context", 1)[1].split("## Policy Check", 1)[0]
            self.assertIn(
                "CMHC Rental Market Survey covers rental apartments and row houses "
                "with 3+ units only; no market data attached for office.",
                market,
            )
            self.assertNotIn("1 Bedroom", market)

    def test_archive_collision_suffix(self):
        with temp_workdir() as tmp, cache_env():
            run = prepare_property(tmp)
            code, _, err = invoke_finish()
            self.assertEqual(code, 0, err)
            first = paths.runs_dir() / "2026-11-20_120000Z_property_synthetic-city"
            before = {
                path.relative_to(first).as_posix(): hashlib.sha256(path.read_bytes()).hexdigest()
                for path in first.rglob("*") if path.is_file()
            }
            code, _, err = invoke_finish()
            self.assertEqual(code, 0, err)
            self.assertTrue(
                (paths.runs_dir() / "2026-11-20_120000Z_property_synthetic-city-2").is_dir()
            )
            after = {
                path.relative_to(first).as_posix(): hashlib.sha256(path.read_bytes()).hexdigest()
                for path in first.rglob("*") if path.is_file()
            }
            self.assertEqual(before, after)

    def test_summary_lines(self):
        with temp_workdir() as tmp, cache_env():
            run = prepare_property(tmp)
            checked = json.loads((run / "checked.json").read_text(encoding="utf-8"))
            code, out, err = invoke_finish()
            self.assertEqual(code, 0, err)
            lines = out.splitlines()
            self.assertEqual(lines[0], "outputs: run/data.csv, run/calcs.csv, run/handoff.md")
            self.assertEqual(
                lines[1], "archive: runs/2026-11-20_120000Z_property_synthetic-city/"
            )
            self.assertEqual(
                lines[2],
                "rows kept: {0}, set aside: {1}".format(
                    len(checked["kept"]), len(checked["set_aside"])
                ),
            )
            self.assertEqual(lines[3], "fallbacks: 0")
            self.assertEqual(lines[4], "verdict: refinance with conditions (rule line 6)")


if __name__ == "__main__":
    unittest.main()
