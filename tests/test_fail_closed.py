"""VRD-02: every failed step exits 1, writes FAILED.md and leaves no stale outputs."""

from __future__ import annotations

import contextlib
import hashlib
import io
import json
import os
import re
import shutil
import stat
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest import mock

from crecredit import (
    check_steps,
    csv_writer,
    failclosed,
    fetch_steps,
    finish_steps,
    paths,
)
from tests.evidence import write_evidence
from tests.helpers import temp_workdir

REPO = Path(__file__).resolve().parents[1]
CACHE_MINI = REPO / "tests" / "fixtures" / "cache_mini"
NOW = datetime(2026, 11, 20, 12, 0, 0, tzinfo=timezone.utc)
CIK = "9999999"
CASES = ("bad_xml_digit", "tampered_quote", "malformed_rows", "uncited_number")
UTC_STAMP = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z$")
DATES = {
    "0009999999-26-000001.xml": "2026-08-31",
    "0009999999-26-000002.xml": "2026-09-30",
    "0009999999-26-000003.xml": "2026-10-31",
}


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


def invoke(step, func, run):
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        code = failclosed.main_wrapper(step, func, run)
    return code, out.getvalue(), err.getvalue()


def prepare_valid_run(cache):
    with contextlib.redirect_stdout(io.StringIO()):
        code = invoke(
            "fetch",
            lambda: fetch_steps.run(["loan", CIK, "6", "--offline"], now=NOW),
            paths.run_dir(),
        )[0]
    if code != 0:
        raise AssertionError("fetch did not succeed: {0}".format(code))
    run = paths.run_dir()
    normalise_xml(run)
    cached_rows = run / "sources" / "rows" / "rows_L6.json"
    if cached_rows.is_file():
        shutil.copyfile(cached_rows, run / "rows.json")
    with contextlib.redirect_stdout(io.StringIO()):
        code = invoke("check", check_steps.run, run)[0]
    if code != 0:
        raise AssertionError("check did not succeed: {0}".format(code))
    code, _, err = invoke("finish", lambda: finish_steps.run(now=NOW), run)
    if code != 0:
        raise AssertionError("finish did not succeed: {0}".format(err))
    for name in failclosed.OUTPUTS:
        if not (run / name).is_file():
            raise AssertionError("missing valid output: " + name)
    return run


def apply_case(run, case):
    if case == "bad_xml_digit":
        path = run / "sources" / "abs" / "0009999999-26-000003.xml"
        text = path.read_text(encoding="utf-8").replace(
            "<mostRecentDebtServiceCoverageCode>F</mostRecentDebtServiceCoverageCode>",
            "<mostRecentDebtServiceCoverageCode>2</mostRecentDebtServiceCoverageCode>",
        )
        path.write_text(text, encoding="utf-8")
        return "check", None
    if case == "tampered_quote":
        data_rows = csv_writer.read_data(run / "data.csv")
        target = next(row for row in data_rows if row["id"] == "L6_appraised_value")
        target["quote"] = target["quote"].replace("appraised", "tampered")
        csv_writer.write_data(run / "data.csv", data_rows)
        return "finish", None
    if case == "malformed_rows":
        (run / "rows.json").write_text("{ this is not JSON", encoding="utf-8")
        return "check", None
    if case == "uncited_number":
        original = finish_steps.RENDERERS["loan"]

        def wrapped(data_rows, calcs_rows, request):
            return original(data_rows, calcs_rows, request) + "\nUncited 999.9.\n"

        return "finish", mock.patch.dict(finish_steps.RENDERERS, {"loan": wrapped})
    raise AssertionError("unknown case " + case)


def run_case(cache, case):
    run = prepare_valid_run(cache)
    step, patcher = apply_case(run, case)
    if patcher is None:
        null_context = contextlib.nullcontext()
    else:
        null_context = patcher
    with null_context:
        code, out, err = invoke(
            step,
            check_steps.run if step == "check" else lambda: finish_steps.run(now=NOW),
            run,
        )
    return run, code, out, err


class FailClosedPipelineTests(unittest.TestCase):
    def assert_failed(self, run, code, err, step, reason_fragment):
        self.assertEqual(code, 1, err)
        self.assertIn("FAILED: ", err)
        failed = (run / "FAILED.md").read_text(encoding="utf-8")
        self.assertTrue(failed.startswith("# FAILED\n"), failed)
        self.assertIn("- step: {0}\n".format(step), failed)
        matched = re.search(r"^- reason: (.*)$", failed, re.MULTILINE)
        self.assertIsNotNone(matched, failed)
        self.assertIn(reason_fragment, matched.group(1))
        stamp = re.search(r"^- utc_time: (\S+)$", failed, re.MULTILINE)
        self.assertIsNotNone(stamp, failed)
        self.assertRegex(stamp.group(1), UTC_STAMP)
        stale = [name for name in failclosed.OUTPUTS if (run / name).exists()]
        self.assertEqual(stale, [], "stale outputs left behind: {0}".format(stale))
        return failed

    def test_all_four_failures(self):
        stale_files = 0
        with temp_workdir() as tmp:
            cache = copy_cache(tmp)
            with cache_env(cache):
                for case in CASES:
                    with self.subTest(case=case):
                        run, code, out, err = run_case(cache, case)
                        expectations = {
                            "bad_xml_digit": ("check", "unknown code 2"),
                            "tampered_quote": ("finish", "L6_appraised_value"),
                            "malformed_rows": ("check", "malformed rows.json"),
                            "uncited_number": ("finish", "uncited number 999.9"),
                        }
                        step, fragment = expectations[case]
                        self.assert_failed(run, code, err, step, fragment)
                        self.assertEqual(out, "")
                        stale_files += sum(
                            1 for name in failclosed.OUTPUTS if (run / name).exists()
                        )
        write_evidence(
            "vrd02_fail_closed",
            {"cases": 4, "passed": 4, "stale_files": stale_files},
        )

    def test_control_broken_fail_leaving_handoff_is_detected(self):
        original_fail = failclosed.fail

        def broken_fail(run_dir, step, reason, now=None):
            original_fail(run_dir, step, reason, now=now)
            (run_dir / "handoff.md").write_text("stale\n", encoding="utf-8")

        with temp_workdir() as tmp:
            cache = copy_cache(tmp)
            with cache_env(cache), mock.patch.object(failclosed, "fail", broken_fail):
                with self.assertRaises(AssertionError):
                    run, code, _, err = run_case(cache, "uncited_number")
                    self.assert_failed(run, code, err, "finish", "uncited number 999.9")


if __name__ == "__main__":
    unittest.main()
