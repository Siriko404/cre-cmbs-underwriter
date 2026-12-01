"""FINISH step tests for loan mode (Task 17)."""

from __future__ import annotations

import contextlib
import csv
import hashlib
import io
import json
import os
import shutil
import unittest
from datetime import datetime, timezone
from decimal import Decimal
from pathlib import Path
from unittest import mock

from crecredit import check_steps, csv_writer, failclosed, fetch_steps, finish_steps, handoff, loans, paths, policy
from tests.helpers import temp_workdir

REPO = Path(__file__).resolve().parents[1]
CACHE_MINI = REPO / "tests" / "fixtures" / "cache_mini"
NOW = datetime(2026, 11, 20, 12, 0, 0, tzinfo=timezone.utc)
CIK = "9999999"
ACC3 = "0009999999-26-000003"
PROSPECTUS_FIELDS = (
    "whole_cutoff_balance",
    "whole_original_balance",
    "dscr_uw_ps",
    "appraised_value",
    "appraisal_date",
    "phase1",
    "phase2",
    "pca",
    "sponsor",
    "largest_tenant_ps",
)
LOAN_SECTIONS = (
    "## Borrower & Property",
    "## Operating History & Basis",
    "## Coverage, Leverage & Break-Even",
    "## Credit Analysis",
    "## Sensitivities",
    "## Refinance Sizing",
    "## Third-Party Reports",
    "## Policy Check & Verdict",
    "## Limits & Fallbacks",
)


@contextlib.contextmanager
def cache_env(cache=CACHE_MINI):
    key = "CRE_CREDIT_CACHE"
    previous = os.environ.get(key)
    os.environ[key] = str(cache)
    try:
        yield cache
    finally:
        if previous is None:
            os.environ.pop(key, None)
        else:
            os.environ[key] = previous


def make_writable(root):
    root = Path(root)
    for path in [root, *root.rglob("*")]:
        os.chmod(path, path.stat().st_mode | 0o200)


def copy_cache(tmp):
    target = Path(tmp) / "cache"
    shutil.copytree(CACHE_MINI, target)
    make_writable(target)
    return target


def read_calcs():
    with open(paths.run_dir() / "calcs.csv", newline="", encoding="utf-8") as fh:
        return {row["id"]: row for row in csv.DictReader(fh)}


def normalize_loan_codes(run):
    dates = {
        "0009999999-26-000001.xml": "2026-08-31",
        "0009999999-26-000002.xml": "2026-09-30",
        "0009999999-26-000003.xml": "2026-10-31",
    }
    for path in (run / "sources" / "abs").glob("*.xml"):
        text = path.read_text(encoding="utf-8").replace(
            "<mostRecentDebtServiceCoverageCode>1</mostRecentDebtServiceCoverageCode>",
            "<mostRecentDebtServiceCoverageCode>F</mostRecentDebtServiceCoverageCode>",
        )
        if "<reportingPeriodEndDate>" not in text:
            text = text.replace(
                "</assets>",
                "<reportingPeriodEndDate>{0}</reportingPeriodEndDate>\n</assets>".format(
                    dates[path.name]
                ),
            )
        path.write_text(text, encoding="utf-8")
    manifest_path = run / "sources" / "manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    for item in manifest.get("files", []):
        target = run.parent / item.get("path", "")
        if target.parent == run / "sources" / "abs" and target.is_file():
            item["sha256"] = hashlib.sha256(target.read_bytes()).hexdigest()
    manifest_path.write_text(json.dumps(manifest), encoding="utf-8")


def prepare_loan(tmp, cache=CACHE_MINI):
    with contextlib.redirect_stdout(io.StringIO()):
        fetch_steps.run(["loan", CIK, "6", "--offline"], now=NOW)
        normalize_loan_codes(paths.run_dir())
        cached_rows = paths.run_dir() / "sources" / "rows" / "rows_L6.json"
        if cached_rows.is_file():
            shutil.copyfile(cached_rows, paths.run_dir() / "rows.json")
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


class FinishLoanTests(unittest.TestCase):
    def test_load_rows_converts_values_and_kinds(self):
        with temp_workdir() as tmp:
            run = Path(tmp) / "run"
            run.mkdir()
            csv_writer.write_data(run / "data.csv", [
                {"id": "L6_x", "value": Decimal("12.50"), "class": "filed",
                 "source": "sources/a.xml", "locator": "asset=6/loan/x@202610",
                 "quote": "12.50"},
                {"id": "L6_q", "value": None, "class": "filed",
                 "source": "sources/prospectus/lines.txt", "locator": "lines.txt:1",
                 "quote": "balance"},
                {"id": "M_111_B3", "value": Decimal("0.05"), "class": "market",
                 "source": "sources/cmhc/a.xlsx", "locator": "Table 1.1.1!B3 (rel:a)",
                 "quote": "5.0"},
                {"id": "prop_value", "value": Decimal("100"), "class": "user",
                 "source": "user-stated", "locator": "interview:value", "quote": ""},
                {"id": "policy_x", "value": None, "class": "assumption",
                 "source": "data/cre_policy.json", "locator": "x", "quote": ""},
            ])
            loaded = {row["id"]: row for row in finish_steps.load_rows(run / "data.csv")}
            self.assertEqual(loaded["L6_x"]["value"], Decimal("12.50"))
            self.assertIsNone(loaded["L6_q"]["value"])
            self.assertEqual(loaded["L6_x"]["kind"], "xml")
            self.assertEqual(loaded["L6_q"]["kind"], "text")
            self.assertEqual(loaded["M_111_B3"]["kind"], "cell")
            self.assertEqual(loaded["prop_value"]["kind"], "input")
            self.assertEqual(loaded["policy_x"]["kind"], "input")

    def test_loaded_property_xml_rows_compute_loan_measures(self):
        with temp_workdir() as tmp:
            run = Path(tmp) / "run"
            run.mkdir()

            def xml_row(row_id, element, value=None, quote=""):
                return {
                    "id": row_id,
                    "value": value,
                    "unit": "USD" if value is not None else "",
                    "class": "filed",
                    "source": "sources/abs/a.xml",
                    "locator": "asset=6/P0/{0}@202610".format(element),
                    "quote": quote,
                    "as_of": "2026-10-31",
                }

            csv_writer.write_data(run / "data.csv", [
                {
                    "id": "L6_loanStructureCode",
                    "value": None, "unit": "", "class": "filed",
                    "source": "sources/abs/a.xml",
                    "locator": "asset=6/loan/loanStructureCode@202610",
                    "quote": "WL", "as_of": "2026-10-31",
                },
                {
                    "id": "L6_reportPeriodEndScheduledLoanBalanceAmount",
                    "value": Decimal("10000000"), "unit": "USD", "class": "filed",
                    "source": "sources/abs/a.xml",
                    "locator": "asset=6/loan/reportPeriodEndScheduledLoanBalanceAmount@202610",
                    "quote": "10000000", "as_of": "2026-10-31",
                },
                xml_row("L6_P0_mostRecentNetOperatingIncomeAmount", "mostRecentNetOperatingIncomeAmount", Decimal("1000000")),
                xml_row("L6_P0_mostRecentDebtServiceAmount", "mostRecentDebtServiceAmount", Decimal("800000")),
                xml_row("L6_P0_mostRecentPhysicalOccupancyPercentage", "mostRecentPhysicalOccupancyPercentage", Decimal("0.95")),
                xml_row("L6_P0_mostRecentValuationAmount", "mostRecentValuationAmount", Decimal("15000000")),
                xml_row("L6_P0_mostRecentDebtServiceCoverageCode", "mostRecentDebtServiceCoverageCode", quote="F"),
                xml_row("L6_P0_mostRecentFinancialsStartDate", "mostRecentFinancialsStartDate", quote="2025-10-01"),
                xml_row("L6_P0_mostRecentFinancialsEndDate", "mostRecentFinancialsEndDate", quote="2026-09-30"),
            ])
            loaded = {
                row["id"]: row
                for row in finish_steps.load_rows(run / "data.csv")
            }
            self.assertEqual(loaded["L6_P0_mostRecentNetOperatingIncomeAmount"]["level"], "property")
            self.assertEqual(loaded["L6_P0_mostRecentNetOperatingIncomeAmount"]["property_index"], 0)
            aggregate = {
                row["id"]: row
                for row in loans.aggregate("L6", list(loaded.values()), None)
            }
            self.assertEqual(aggregate["L6_noi"]["value"], Decimal("1000000"))
            self.assertEqual(aggregate["L6_ds"]["value"], Decimal("800000"))
            self.assertEqual(aggregate["L6_dscr"]["value"], Decimal("1.25"))
            self.assertEqual(aggregate["L6_occupancy"]["value"], Decimal("0.95"))
            self.assertEqual(aggregate["L6_valuation"]["value"], Decimal("15000000"))
            computed = {
                row["id"]: row
                for row in finish_steps.compute(
                    "loan", list(loaded.values()),
                    {"mode": "loan", "asset": "6", "as_of": "2026-10-31"},
                    policy.load(),
                )
            }
            self.assertEqual(computed["L6_noi"]["value"], Decimal("1000000"))
            self.assertEqual(computed["L6_ltv"]["value"], Decimal("10000000") / Decimal("15000000"))

    def test_loan_outputs_and_sections(self):
        with temp_workdir() as tmp, cache_env():
            run = prepare_loan(tmp)
            code, out, err = invoke_finish()
            self.assertEqual(code, 0, err)
            self.assertEqual(err, "")
            for name in ("data.csv", "calcs.csv", "handoff.md"):
                self.assertTrue((run / name).is_file(), name)
            page = (run / "handoff.md").read_text(encoding="utf-8")
            positions = [page.index(section) for section in LOAN_SECTIONS]
            self.assertEqual(positions, sorted(positions))
            self.assertEqual(page.count("## "), len(LOAN_SECTIONS))
            data_rows = csv_writer.read_data(run / "data.csv")
            calc_rows = csv_writer.read_calcs(run / "calcs.csv")
            self.assertEqual(handoff.audit(page, data_rows, calc_rows), [])
            self.assertIn("L6_outcome", read_calcs())
            self.assertTrue((paths.runs_dir() / "2026-11-20_120000Z_9999999_L6").is_dir())
            self.assertIn("outputs: run/data.csv, run/calcs.csv, run/handoff.md\n", out)

    def test_audit_failure_exit1(self):
        with temp_workdir() as tmp, cache_env():
            run = prepare_loan(tmp)
            original = finish_steps.RENDERERS["loan"]

            def bad_renderer(data_rows, calcs_rows, request):
                return original(data_rows, calcs_rows, request) + "\nUncited 999.9.\n"

            for name in ("calcs.csv", "handoff.md"):
                (run / name).write_text("stale\n", encoding="utf-8")
            with mock.patch.dict(finish_steps.RENDERERS, {"loan": bad_renderer}):
                code, out, err = invoke_finish()
            self.assertEqual(code, 1)
            self.assertEqual(out, "")
            self.assertIn("FAILED: ", err)
            self.assertIn("- step: finish\n", (run / "FAILED.md").read_text(encoding="utf-8"))
            for name in failclosed.OUTPUTS:
                self.assertFalse((run / name).exists(), name)
            self.assertFalse(list(paths.runs_dir().glob("*")))

    def test_tampered_quote_after_check_exit1(self):
        with temp_workdir() as tmp, cache_env():
            run = prepare_loan(tmp)
            data_rows = csv_writer.read_data(run / "data.csv")
            target = next(row for row in data_rows if row["id"] == "L6_appraised_value")
            target["quote"] = target["quote"].replace("appraised", "tampered")
            csv_writer.write_data(run / "data.csv", data_rows)
            code, out, err = invoke_finish()
            self.assertEqual(code, 1)
            self.assertEqual(out, "")
            self.assertIn("FAILED: ", err)
            failed = (run / "FAILED.md").read_text(encoding="utf-8")
            self.assertIn("- step: finish\n", failed)
            self.assertIn("L6_appraised_value", failed)
            for name in failclosed.OUTPUTS:
                self.assertFalse((run / name).exists(), name)

    def test_fallbacks_listed_in_limits(self):
        with temp_workdir() as tmp:
            cache = copy_cache(tmp)
            index_path = cache / "index.json"
            index = json.loads(index_path.read_text(encoding="utf-8"))
            index["trusts"][CIK]["filings"] = index["trusts"][CIK]["filings"][:1]
            index_path.write_text(json.dumps(index), encoding="utf-8")
            with cache_env(cache):
                run = prepare_loan(tmp, cache)
                code, out, err = invoke_finish()
            self.assertEqual(code, 0, err)
            calcs = read_calcs()
            self.assertEqual(calcs["run_fallback_fewer_filings"]["policy_line"], "fallback")
            page = (run / "handoff.md").read_text(encoding="utf-8")
            limits = page.split("## Limits & Fallbacks", 1)[1]
            self.assertIn("run_fallback_fewer_filings", limits)
            self.assertIn("fallback: fewer_filings", limits)
            self.assertIn("fallbacks: 1\n", out)

    def test_no_prospectus_e2e(self):
        with temp_workdir() as tmp:
            cache = copy_cache(tmp)
            index_path = cache / "index.json"
            index = json.loads(index_path.read_text(encoding="utf-8"))
            entry = index["trusts"][CIK]
            entry["prospectus"] = None
            entry["prospectus_filing_date"] = None
            entry["rows"] = {}
            xml_rel = "trusts/9999999/" + ACC3 + ".xml"
            xml_path = cache / xml_rel
            xml = xml_path.read_text(encoding="utf-8").replace(
                "<loanStructureCode>WL</loanStructureCode>",
                "<loanStructureCode>A1</loanStructureCode>",
            )
            xml_path.write_text(xml, encoding="utf-8")
            index["sha256"][xml_rel] = hashlib.sha256(xml.encode("utf-8")).hexdigest()
            index_path.write_text(json.dumps(index), encoding="utf-8")
            with cache_env(cache):
                with contextlib.redirect_stdout(io.StringIO()):
                    fetch_steps.run(["loan", CIK, "6", "--offline"], now=NOW)
                    normalize_loan_codes(paths.run_dir())
                    check_steps.run()
                run = paths.run_dir()
                code, out, err = invoke_finish()
            self.assertEqual(code, 0, err)
            calcs = read_calcs()
            for field in PROSPECTUS_FIELDS:
                row = calcs["L6_" + field]
                self.assertEqual(row["value"], "")
                self.assertEqual(row["note"], "not computed (no prospectus found)")
            for row_id in (
                "L6_balance", "L6_ltv", "L6_debt_yield", "L6_dscr_uw",
                "L6_annualization", "L6_S1_amount", "L6_rate_p100_ltv",
            ):
                self.assertEqual(calcs[row_id]["note"], "not computed (no prospectus found)")
            self.assertEqual(calcs["run_fallback_no_prospectus"]["policy_line"], "fallback")
            page = (run / "handoff.md").read_text(encoding="utf-8")
            self.assertIn("no prospectus found", page.split("## Limits & Fallbacks", 1)[1])
            self.assertIn("fallbacks: 1\n", out)
            self.assertIn("verdict: not completed (data missing) (rule line 3)\n", out)

    def test_archive_collision_suffix(self):
        with temp_workdir() as tmp, cache_env():
            run = prepare_loan(tmp)
            code, _, err = invoke_finish()
            self.assertEqual(code, 0, err)
            first = paths.runs_dir() / "2026-11-20_120000Z_9999999_L6"
            before = {
                path.relative_to(first).as_posix(): hashlib.sha256(path.read_bytes()).hexdigest()
                for path in first.rglob("*") if path.is_file()
            }
            code, _, err = invoke_finish()
            self.assertEqual(code, 0, err)
            second = paths.runs_dir() / "2026-11-20_120000Z_9999999_L6-2"
            self.assertTrue(second.is_dir())
            after = {
                path.relative_to(first).as_posix(): hashlib.sha256(path.read_bytes()).hexdigest()
                for path in first.rglob("*") if path.is_file()
            }
            self.assertEqual(before, after)
            self.assertFalse((run / "FAILED.md").exists())

    def test_summary_lines(self):
        with temp_workdir() as tmp, cache_env():
            run = prepare_loan(tmp)
            checked = json.loads((run / "checked.json").read_text(encoding="utf-8"))
            code, out, err = invoke_finish()
            self.assertEqual(code, 0, err)
            lines = out.splitlines()
            self.assertEqual(lines[0], "outputs: run/data.csv, run/calcs.csv, run/handoff.md")
            self.assertEqual(lines[1], "archive: runs/2026-11-20_120000Z_9999999_L6/")
            self.assertEqual(
                lines[2],
                "rows kept: {0}, set aside: {1}".format(
                    len(checked["kept"]), len(checked["set_aside"])
                ),
            )
            self.assertEqual(lines[3], "fallbacks: 0")
            self.assertEqual(lines[4], "verdict: renew / refinance as proposed (rule line 7)")


if __name__ == "__main__":
    unittest.main()
