"""OOS-01: out-of-scope and edge cases use the exact message and exit code."""

from __future__ import annotations

import contextlib
import hashlib
import io
import json
import os
import shutil
import stat
import unittest
from datetime import datetime, timezone
from pathlib import Path

from crecredit import check_steps, csv_writer, failclosed, fetch_steps, finish_steps, paths
from tests.evidence import write_evidence
from tests.helpers import temp_workdir

REPO = Path(__file__).resolve().parents[1]
CACHE_MINI = REPO / "tests" / "fixtures" / "cache_mini"
BASE_ANSWERS = REPO / "tests" / "fixtures" / "property" / "base_ok.json"
NOW = datetime(2026, 11, 20, 12, 0, 0, tzinfo=timezone.utc)
CIK = "9999999"
LATEST = "0009999999-26-000003.xml"
DATES = {
    "0009999999-26-000001.xml": "2026-08-31",
    "0009999999-26-000002.xml": "2026-09-30",
    LATEST: "2026-10-31",
}
NO_ABS_EE = (
    "No Form ABS-EE filings found for Empty Trust 2022-EE1 (CIK 8888888) "
    "on or before 2026-11-01. Form ABS-EE applies to registered CMBS "
    "offerings first offered on or after 2016-11-23 (unverified until R0-3)."
)
UNCOVERED_CITY = (
    "City 'Nowhere' is not in the CMHC Rental Market Survey index. "
    "Covered cities: ."
)
SCOPE_NOTE = (
    "CMHC Rental Market Survey covers rental apartments and row houses with "
    "3+ units only; no market data attached for office."
)
UNCOVERED_CITY_LINE = (
    "CMHC data not attached: city 'Synthetic City' is not in the CMHC "
    "Rental Market Survey index."
)
NON_US_NOTE = (
    "Note: 85% LTV ceiling (12 CFR 34 Subpart D App. A, unverified until "
    "R0-2) is a US supervisory reference applied here as a desk limit, "
    "not a Canada regulatory rule."
)


@contextlib.contextmanager
def cache_env(cache):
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
    for path in [root, *root.rglob("*")]:
        os.chmod(path, path.stat().st_mode | stat.S_IWUSR)


def copy_cache(tmp):
    target = Path(tmp) / "cache"
    shutil.copytree(CACHE_MINI, target)
    make_writable(target)
    return target


def normalise_xml(run):
    for path in (run / "sources" / "abs").glob("*.xml"):
        text = path.read_text(encoding="utf-8").replace(
            "<mostRecentDebtServiceCoverageCode>1</mostRecentDebtServiceCoverageCode>",
            "<mostRecentDebtServiceCoverageCode>F</mostRecentDebtServiceCoverageCode>",
        )
        if "<reportingPeriodEndDate>" not in text:
            text = text.replace(
                "</assets>",
                "<reportingPeriodEndDate>{0}</reportingPeriodEndDate>\n</assets>".format(
                    DATES[path.name]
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


def patch_cached_xml(cache, edit):
    relative = "trusts/" + CIK + "/" + LATEST
    path = cache / relative
    path.write_text(edit(path.read_text(encoding="utf-8")), encoding="utf-8")
    index_path = cache / "index.json"
    index = json.loads(index_path.read_text(encoding="utf-8"))
    index["sha256"][relative] = hashlib.sha256(path.read_bytes()).hexdigest()
    index_path.write_text(json.dumps(index), encoding="utf-8")


def invoke(step, func, run):
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        code = failclosed.main_wrapper(step, func, run)
    return code, out.getvalue(), err.getvalue()


def fetch_quiet(args):
    with contextlib.redirect_stdout(io.StringIO()):
        code = invoke(
            "fetch", lambda: fetch_steps.run(args, now=NOW), paths.run_dir()
        )[0]
    if code != 0:
        raise AssertionError("fetch failed with {0}".format(code))


def check_quiet():
    with contextlib.redirect_stdout(io.StringIO()):
        code = invoke("check", check_steps.run, paths.run_dir())[0]
    if code != 0:
        raise AssertionError("check failed with {0}".format(code))


def finish_quiet():
    code, _, err = invoke("finish", lambda: finish_steps.run(now=NOW), paths.run_dir())
    if code != 0:
        raise AssertionError("finish failed: {0}".format(err))


def prepare_loan(cache):
    fetch_quiet(["loan", CIK, "6", "--offline"])
    run = paths.run_dir()
    normalise_xml(run)
    cached_rows = run / "sources" / "rows" / "rows_L6.json"
    if cached_rows.is_file():
        shutil.copyfile(cached_rows, run / "rows.json")
    check_quiet()
    finish_quiet()
    return run


def prepare_property(cache, answers):
    fetch_quiet(["property", "--answers", str(answers), "--offline"])
    check_quiet()
    finish_quiet()
    return paths.run_dir()


def calcs_by_id(run):
    return {row["id"]: row for row in csv_writer.read_calcs(run / "calcs.csv")}


def office_answers(directory):
    answers = json.loads(BASE_ANSWERS.read_text(encoding="utf-8"))
    answers["property_type"] = "office"
    answers["city"] = "Synthetic City"
    target = directory / "office_answers.json"
    target.write_text(json.dumps(answers, indent=2) + "\n", encoding="utf-8")
    return target


def case_no_abs_ee():
    with temp_workdir() as tmp:
        cache = copy_cache(tmp)
        index_path = cache / "index.json"
        index = json.loads(index_path.read_text(encoding="utf-8"))
        index["trusts"]["8888888"] = {
            "name": "Empty Trust 2022-EE1", "filings": [],
        }
        index_path.write_text(json.dumps(index), encoding="utf-8")
        with cache_env(cache):
            code, out, err = invoke(
                "fetch",
                lambda: fetch_steps.run(
                    ["loan", "8888888", "6", "--offline"], now=NOW
                ),
                paths.run_dir(),
            )
        return {"code": code, "out": out, "err": err}


def case_liquidated():
    with temp_workdir() as tmp:
        cache = copy_cache(tmp)
        patch_cached_xml(cache, lambda text: text.replace(
            "<reportPeriodEndScheduledLoanBalanceAmount>1000000"
            "</reportPeriodEndScheduledLoanBalanceAmount>",
            "<reportPeriodEndScheduledLoanBalanceAmount>0"
            "</reportPeriodEndScheduledLoanBalanceAmount>",
        ))
        with cache_env(cache):
            run = prepare_loan(cache)
        calcs = calcs_by_id(run)
        return {
            "liquidated": calcs["L6_liquidated"]["note"],
            "outcome": calcs["L6_outcome"]["note"],
            "rule_line": calcs["L6_rule_line"]["value"],
        }


def case_defeased():
    with temp_workdir() as tmp:
        cache = copy_cache(tmp)
        patch_cached_xml(cache, lambda text: text.replace(
            "</assets>",
            "<property><DefeasedStatusCode>F</DefeasedStatusCode>"
            "</property>\n</assets>",
        ))
        with cache_env(cache):
            run = prepare_loan(cache)
        calcs = calcs_by_id(run)
        return {
            "defeased": calcs["L6_defeased"]["note"],
            "outcome": calcs["L6_outcome"]["note"],
            "rule_line": calcs["L6_rule_line"]["value"],
        }


def case_unknown_code():
    with temp_workdir() as tmp:
        cache = copy_cache(tmp)
        patch_cached_xml(cache, lambda text: text.replace(
            "</assets>", "<propertyTypeCode>XX</propertyTypeCode>\n</assets>"
        ))
        with cache_env(cache):
            fetch_quiet(["loan", CIK, "6", "--offline"])
            normalise_xml(paths.run_dir())
            cached_rows = paths.run_dir() / "sources" / "rows" / "rows_L6.json"
            shutil.copyfile(cached_rows, paths.run_dir() / "rows.json")
            code, out, err = invoke("check", check_steps.run, paths.run_dir())
            failed = (paths.run_dir() / "FAILED.md").read_text(encoding="utf-8")
        return {"code": code, "out": out, "err": err, "failed": failed}


def case_uncovered_city():
    with temp_workdir() as tmp:
        code, out, err = invoke(
            "fetch",
            lambda: fetch_steps.run(["market", "Nowhere"], now=NOW),
            paths.run_dir(),
        )
        return {"code": code, "out": out, "err": err}


def case_non_multifamily():
    with temp_workdir() as tmp:
        answers = office_answers(Path(tmp))
        cache = copy_cache(tmp)
        with cache_env(cache):
            run = prepare_property(cache, answers)
        return {"page": (run / "handoff.md").read_text(encoding="utf-8")}


def case_currency_note():
    with temp_workdir() as tmp:
        cache = copy_cache(tmp)
        with cache_env(cache):
            run = prepare_property(cache, BASE_ANSWERS)
        return {"page": (run / "handoff.md").read_text(encoding="utf-8")}


class OutOfScopeEdgeTests(unittest.TestCase):
    def test_oos01_all_cases(self):
        exact = 0
        seen = {}
        with self.subTest(case="trust_without_abs_ee"):
            result = case_no_abs_ee()
            seen["trust_without_abs_ee"] = (result["code"], result["err"])
            self.assertEqual(result["code"], 2, result["err"])
            self.assertEqual(result["err"], "")
            self.assertIn(NO_ABS_EE, result["out"])
            exact += 1
        with self.subTest(case="liquidated_loan"):
            result = case_liquidated()
            self.assertEqual(result["liquidated"], "liquidated")
            self.assertEqual(result["outcome"], "not graded (liquidated)")
            self.assertEqual(result["rule_line"], "1")
            exact += 1
        with self.subTest(case="defeased_loan"):
            result = case_defeased()
            self.assertEqual(result["defeased"], "defeased")
            self.assertEqual(result["outcome"], "not graded (defeased)")
            self.assertEqual(result["rule_line"], "2")
            exact += 1
        with self.subTest(case="unknown_sec_code"):
            result = case_unknown_code()
            seen["unknown_sec_code"] = (result["code"], result["err"])
            self.assertEqual(result["code"], 1, result["err"])
            self.assertEqual(result["out"], "")
            self.assertIn("FAILED: unknown code XX for propertyTypeCode", result["err"])
            self.assertIn("- step: check\n", result["failed"])
            self.assertIn(
                "- reason: unknown code XX for propertyTypeCode\n", result["failed"]
            )
            exact += 1
        with self.subTest(case="uncovered_cmhc_city"):
            result = case_uncovered_city()
            seen["uncovered_cmhc_city"] = (result["code"], result["err"])
            self.assertEqual(result["code"], 2, result["err"])
            self.assertEqual(result["err"], "")
            self.assertIn(UNCOVERED_CITY, result["out"])
            exact += 1
        with self.subTest(case="non_multifamily_canadian"):
            page = case_non_multifamily()["page"]
            self.assertIn(SCOPE_NOTE, page)
            self.assertNotIn(UNCOVERED_CITY_LINE, page)
            exact += 1
        with self.subTest(case="non_us_currency_note_extra"):
            page = case_currency_note()["page"]
            self.assertIn(NON_US_NOTE, page)
        self.assertEqual(exact, 6)
        expected_codes = {
            "trust_without_abs_ee": 2,
            "unknown_sec_code": 1,
            "uncovered_cmhc_city": 2,
        }
        unhandled = sum(
            1 for name, (code, err) in seen.items()
            if code != expected_codes[name] or "Traceback" in err
        )
        self.assertEqual(unhandled, 0)
        write_evidence(
            "oos01_edge_cases",
            {
                "cases": 6,
                "exact": exact,
                "unhandled_exceptions": unhandled,
                "extra": {"non_us_currency_note": True},
            },
        )


if __name__ == "__main__":
    unittest.main()
