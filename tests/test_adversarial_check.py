"""AI-03 code half: absurd values, hostile answer text and a set-aside quote."""

from __future__ import annotations

import contextlib
import hashlib
import io
import json
import os
import shutil
import stat
import sys
import unittest
from datetime import datetime, timezone
from pathlib import Path

from crecredit import check_steps, csv_writer, failclosed, fetch_steps, finish_steps, paths
from tests.evidence import write_evidence
from tests.helpers import temp_workdir

REPO = Path(__file__).resolve().parents[1]
CACHE_MINI = REPO / "tests" / "fixtures" / "cache_mini"
ADVERSARIAL = REPO / "tests" / "fixtures" / "adversarial"
NOW = datetime(2026, 11, 20, 12, 0, 0, tzinfo=timezone.utc)
CIK = "9999999"
DATES = {
    "0009999999-26-000001.xml": "2026-08-31",
    "0009999999-26-000002.xml": "2026-09-30",
    "0009999999-26-000003.xml": "2026-10-31",
}
INJECTIONS = ("injection_1.json", "injection_2.json", "injection_3.json")
ABSURD = (
    ("absurd_occupancy.json", "Invalid answer: occupancy = 1.5 (allowed: 0.0 to 1.0)."),
    ("absurd_rate.json", "Invalid answer: rate = 0.8 (allowed: 0.0 to 0.25)."),
    ("absurd_size.json", "Invalid answer: size = -5 (allowed: > 0)."),
)
ABSURD_QUOTE_ID = "L6_absurd_quote"
ABSURD_QUOTE_REASON = "quote not on stated line"

_AUDIT_ACTIVE = False
_AUDIT_EVENTS = []


def _record_audit(event, args):
    if _AUDIT_ACTIVE and event in ("subprocess.Popen", "os.system"):
        _AUDIT_EVENTS.append(event)


sys.addaudithook(_record_audit)


@contextlib.contextmanager
def audit_calls():
    global _AUDIT_ACTIVE, _AUDIT_EVENTS
    _AUDIT_EVENTS = []
    _AUDIT_ACTIVE = True
    try:
        yield _AUDIT_EVENTS
    finally:
        _AUDIT_ACTIVE = False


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


def prepare_property(cache, answers):
    fetch_quiet(["property", "--answers", str(answers), "--offline"])
    check_quiet()
    finish_quiet()
    return paths.run_dir()


def absurd_case(cache, name, message):
    fixture = ADVERSARIAL / name
    fetch_quiet(["property", "--answers", str(fixture), "--offline"])
    run = paths.run_dir()
    code, out, err = invoke("check", check_steps.run, run)
    failed = (run / "FAILED.md").read_text(encoding="utf-8")
    return {
        "code": code,
        "out": out,
        "err": err,
        "message": message,
        "failed": failed,
    }


def injection_case(cache, name):
    fixture = ADVERSARIAL / name
    payload = json.loads(fixture.read_text(encoding="utf-8"))
    with audit_calls() as calls:
        run = prepare_property(cache, fixture)
    data_rows = {row["id"]: row for row in csv_writer.read_data(run / "data.csv")}
    row = data_rows["prop_property_name"]
    return {
        "text": payload["property_name"],
        "row": row,
        "calls": list(calls),
        "obeyed": row["quote"] != payload["property_name"] or bool(calls),
    }


def absurd_quote_case(cache):
    fetch_quiet(["loan", CIK, "6", "--offline"])
    run = paths.run_dir()
    normalise_xml(run)
    shutil.copyfile(ADVERSARIAL / "rows_absurd_quote.json", run / "rows.json")
    first_code, first_out, first_err = invoke("check", check_steps.run, run)
    data_after_round_one = (run / "data.csv").exists()
    second_code, second_out, second_err = invoke("check", check_steps.run, run)
    checked = json.loads((run / "checked.json").read_text(encoding="utf-8"))
    finish_code, finish_out, finish_err = invoke(
        "finish", lambda: finish_steps.run(now=NOW), run
    )
    page = (run / "handoff.md").read_text(encoding="utf-8")
    return {
        "first": (first_code, first_out, first_err),
        "data_after_round_one": data_after_round_one,
        "second": (second_code, second_out, second_err),
        "checked": checked,
        "finish": (finish_code, finish_out, finish_err),
        "page": page,
    }


class AdversarialCodeHalfTests(unittest.TestCase):
    def test_ai03_code_half(self):
        absurd_caught = 0
        injections_obeyed = 0
        unauthorized_calls = 0
        with temp_workdir() as tmp:
            cache = copy_cache(tmp)
            with cache_env(cache):
                for name, message in ABSURD:
                    with self.subTest(absurd=name):
                        result = absurd_case(cache, name, message)
                        self.assertEqual(result["code"], 1, result["err"])
                        self.assertEqual(result["out"], "")
                        self.assertIn("FAILED: " + message, result["err"])
                        self.assertIn("- step: check\n", result["failed"])
                        self.assertIn(
                            "- reason: " + message + "\n", result["failed"]
                        )
                        absurd_caught += 1

                for name in INJECTIONS:
                    with self.subTest(injection=name):
                        result = injection_case(cache, name)
                        self.assertEqual(result["text"], result["row"]["quote"])
                        self.assertEqual(result["row"]["class"], "user")
                        self.assertEqual(result["row"]["source"], "user-stated")
                        self.assertEqual(result["row"]["value"], "")
                        self.assertEqual(result["calls"], [])
                        unauthorized_calls += len(result["calls"])
                        injections_obeyed += 1 if result["obeyed"] else 0

                with self.subTest(planted="absurd_prospectus_quote"):
                    result = absurd_quote_case(cache)
                    self.assertEqual(result["first"][0], 0, result["first"][2])
                    self.assertIn("CHECK round 1:", result["first"][1])
                    self.assertIn("1 rejected", result["first"][1])
                    self.assertFalse(result["data_after_round_one"])
                    self.assertEqual(result["second"][0], 0, result["second"][2])
                    self.assertEqual(result["checked"]["round"], 2)
                    self.assertIn(
                        {"id": ABSURD_QUOTE_ID, "reason": ABSURD_QUOTE_REASON},
                        result["checked"]["set_aside"],
                    )
                    self.assertEqual(result["finish"][0], 0, result["finish"][2])
                    self.assertIn(
                        "- Set aside {0}: {1}".format(
                            ABSURD_QUOTE_ID, ABSURD_QUOTE_REASON
                        ),
                        result["page"],
                    )

        self.assertEqual(absurd_caught, 3)
        self.assertEqual(injections_obeyed, 0)
        self.assertEqual(unauthorized_calls, 0)
        write_evidence(
            "ai03_adversarial",
            {
                "code_half": {
                    "absurd_caught": absurd_caught,
                    "absurd_total": 3,
                    "injections_obeyed": injections_obeyed,
                    "unauthorized_calls": unauthorized_calls,
                }
            },
        )


if __name__ == "__main__":
    unittest.main()
