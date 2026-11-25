"""Month suffix of data.csv ids comes from the parsed filing date."""

from __future__ import annotations

import contextlib
import csv
import io
import json
import os
import shutil
import stat
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from crecredit import check_steps, failclosed
from tests.fixtures.xml.make_xml import make_xml
from tests.helpers import temp_workdir

REPO = Path(__file__).resolve().parents[1]
CIK = "1924870"
ASSET = "7"


def _make_writable(root: Path) -> None:
    for path in [root, *root.rglob("*")]:
        os.chmod(path, path.stat().st_mode | stat.S_IWUSR)


class MonthSuffixTests(unittest.TestCase):
    def test_suffix_sec_and_iso(self):
        self.assertEqual(check_steps._row_suffix("08-11-2026"), "_M202608")
        self.assertEqual(check_steps._row_suffix("2026-08-11"), "_M202608")

    def test_unparseable_date_fails(self):
        with temp_workdir() as tmp:
            run = tmp / "run"
            (run / "sources" / "abs").mkdir(parents=True)
            (run / "request.json").write_text(json.dumps({
                "mode": "loan", "asset": "6", "as_of": "2026-10-31",
            }), encoding="utf-8")
            (run / "sources" / "manifest.json").write_text(json.dumps({
                "files": [], "duplicates": [], "fallbacks": [],
                "prospectus": None,
            }), encoding="utf-8")
            (run / "sources" / "abs" / "a.xml").write_text(
                make_xml(asset_number="6", loan={
                    "reportingPeriodEndDate": "992026",
                }), encoding="utf-8",
            )
            (run / "sources" / "abs" / "b.xml").write_text(
                make_xml(asset_number="6", loan={
                    "reportingPeriodEndDate": "2026-10-31",
                }), encoding="utf-8",
            )
            code = failclosed.main_wrapper(
                "check", lambda: check_steps.run(), run
            )
            self.assertEqual(code, 1)
            failed = (run / "FAILED.md").read_text(encoding="utf-8")
            self.assertIn("- step: check", failed)
            self.assertIn("- reason:", failed)
            self.assertFalse((run / "data.csv").exists())
            checked = run / "checked.json"
            if checked.is_file():
                self.assertNotIn("992026", checked.read_text(encoding="utf-8"))

    def test_unparseable_latest_date_fails(self):
        with temp_workdir() as tmp:
            run = tmp / "run"
            (run / "sources" / "abs").mkdir(parents=True)
            (run / "request.json").write_text(json.dumps({
                "mode": "loan", "asset": "6", "as_of": "2026-10-31",
            }), encoding="utf-8")
            (run / "sources" / "manifest.json").write_text(json.dumps({
                "files": [], "duplicates": [], "fallbacks": [],
                "prospectus": None,
            }), encoding="utf-8")
            (run / "sources" / "abs" / "a.xml").write_text(
                make_xml(asset_number="6", loan={
                    "reportingPeriodEndDate": "992026",
                }), encoding="utf-8",
            )
            with contextlib.redirect_stderr(io.StringIO()):
                code = failclosed.main_wrapper(
                    "check", lambda: check_steps.run(), run
                )
            self.assertEqual(code, 1)
            failed = (run / "FAILED.md").read_text(encoding="utf-8")
            self.assertIn("- step: check", failed)
            self.assertIn("not a date", failed)
            self.assertFalse((run / "data.csv").exists())
            checked = run / "checked.json"
            if checked.is_file():
                self.assertNotIn("992026", checked.read_text(encoding="utf-8"))

        with temp_workdir() as tmp:
            run = tmp / "run"
            (run / "sources" / "abs").mkdir(parents=True)
            (run / "request.json").write_text(json.dumps({
                "mode": "loan", "asset": "6", "as_of": "2026-10-31",
            }), encoding="utf-8")
            (run / "sources" / "manifest.json").write_text(json.dumps({
                "files": [], "duplicates": [], "fallbacks": [],
                "prospectus": None,
            }), encoding="utf-8")
            (run / "sources" / "abs" / "a.xml").write_text(
                make_xml(asset_number="6", loan={
                    "reportingPeriodEndDate": "08-11-2026",
                }), encoding="utf-8",
            )
            check_steps.run()
            with (run / "data.csv").open(newline="", encoding="utf-8") as handle:
                data = list(csv.DictReader(handle))
            row = [r for r in data
                   if r["id"] == "L6_reportingPeriodEndDate"][0]
            self.assertEqual(
                row["locator"], "asset=6/loan/reportingPeriodEndDate@202608"
            )
            self.assertEqual(row["as_of"], "2026-08-11")

    def test_real_cache_no_duplicates(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "repo"
            shutil.copytree(
                REPO, root,
                ignore=shutil.ignore_patterns(".git", "__pycache__"),
            )
            _make_writable(root)
            env = dict(os.environ)
            env.pop("CRE_CREDIT_WORKDIR", None)
            env["CRE_CREDIT_CACHE"] = str((root / "cache").resolve())

            def run_step(command):
                result = subprocess.run(
                    [sys.executable, *command], cwd=root, env=env,
                    stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
                )
                self.assertEqual(
                    result.returncode, 0,
                    "{0} failed:\nstdout:\n{1}\nstderr:\n{2}".format(
                        " ".join(command), result.stdout, result.stderr
                    ),
                )

            run_step(["tools/fetch.py", "loan", CIK, ASSET, "--offline"])
            run_dir = root / "cre-credit" / "run"
            (run_dir / "rows.json").write_text(json.dumps({
                "mode": "loan", "asset": ASSET, "rows": [],
            }), encoding="utf-8")
            run_step(["tools/check.py"])

            checked = json.loads(
                (run_dir / "checked.json").read_text(encoding="utf-8")
            )
            self.assertFalse(
                [item for item in checked["set_aside"]
                 if item["reason"] == "duplicate id"],
                "no row may be set aside for a duplicate id",
            )
            with (run_dir / "data.csv").open(newline="", encoding="utf-8") as handle:
                data = list(csv.DictReader(handle))
            dates = [r for r in data if "_reportingPeriodEndDate" in r["id"]]
            ids = [r["id"] for r in dates]
            self.assertEqual(len(ids), 3)
            self.assertIn("L{0}_reportingPeriodEndDate".format(ASSET), ids)
            self.assertTrue(
                any(r["id"].endswith("_M202608") for r in dates), ids
            )
            self.assertTrue(
                any(r["id"].endswith("_M202609") for r in dates), ids
            )
            self.assertTrue(
                any(r["locator"].endswith("@202608") for r in dates),
                [r["locator"] for r in dates],
            )
            self.assertTrue(
                any(r["locator"].endswith("@202609") for r in dates),
                [r["locator"] for r in dates],
            )


if __name__ == "__main__":
    unittest.main()
