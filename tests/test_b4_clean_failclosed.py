"""B4: every exit-1 path in FETCH, CHECK and FINISH leaves zero stale outputs and writes FAILED.md."""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from crecredit import failclosed
from tests.fixtures.synthetic.make_synthetic_loan import (
    REPO,
    base_loan_fields,
    base_prop_fields,
    build_cache,
)

UTC_STAMP = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z$")


class B4CleanFailClosedTests(unittest.TestCase):
    def _assert_clean_fail(self, proc, run_dir: Path, step: str, reason_fragment: str) -> None:
        self.assertEqual(proc.returncode, 1, f"expected exit 1, stderr={proc.stderr}")
        self.assertNotIn("Traceback", proc.stderr)
        failed_path = run_dir / "FAILED.md"
        self.assertTrue(failed_path.is_file(), "FAILED.md missing")
        failed = failed_path.read_text(encoding="utf-8")
        self.assertTrue(failed.startswith("# FAILED\n"), failed)
        self.assertIn(f"- step: {step}\n", failed)
        m_reason = re.search(r"^- reason: (.*)$", failed, re.MULTILINE)
        self.assertIsNotNone(m_reason, failed)
        self.assertIn(reason_fragment, m_reason.group(1))
        m_utc = re.search(r"^- utc_time: (\S+)$", failed, re.MULTILINE)
        self.assertIsNotNone(m_utc, failed)
        self.assertRegex(m_utc.group(1), UTC_STAMP)
        for name in failclosed.OUTPUTS:
            self.assertFalse((run_dir / name).exists(), f"stale output left behind: {name}")

    def _plant_stale_outputs(self, run_dir: Path) -> None:
        run_dir.mkdir(parents=True, exist_ok=True)
        for name in failclosed.OUTPUTS:
            (run_dir / name).write_text("stale content\n", encoding="utf-8")

    def test_fetch_exit1_paths_leave_no_outputs(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            wdir = root / "workdir"
            run_dir = wdir / "run"
            env = dict(os.environ)
            env["CRE_CREDIT_WORKDIR"] = str(wdir)

            # 1. Missing --answers file
            self._plant_stale_outputs(run_dir)
            proc = subprocess.run(
                [sys.executable, "tools/fetch.py", "property", "--answers", str(root / "missing.json"), "--offline"],
                cwd=REPO, env=env, capture_output=True, text=True,
            )
            self._assert_clean_fail(proc, run_dir, "fetch", "missing")

            # 2. Invalid JSON in --answers file
            bad_ans = root / "bad_answers.json"
            bad_ans.write_text("{not-json", encoding="utf-8")
            self._plant_stale_outputs(run_dir)
            proc = subprocess.run(
                [sys.executable, "tools/fetch.py", "property", "--answers", str(bad_ans), "--offline"],
                cwd=REPO, env=env, capture_output=True, text=True,
            )
            self._assert_clean_fail(proc, run_dir, "fetch", "invalid")

            # 3. Missing/unreadable cache index
            empty_cache = root / "empty_cache"
            empty_cache.mkdir()
            env["CRE_CREDIT_CACHE"] = str(empty_cache)
            self._plant_stale_outputs(run_dir)
            proc = subprocess.run(
                [sys.executable, "tools/fetch.py", "loan", "8880401", "10", "--offline"],
                cwd=REPO, env=env, capture_output=True, text=True,
            )
            self._assert_clean_fail(proc, run_dir, "fetch", "cache index missing")

    def test_check_exit1_paths_leave_no_outputs(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            cdir = build_cache(
                root, "8880402", "Synthetic Trust B4",
                [("10", base_loan_fields(), [base_prop_fields()])],
                acc_prefix="0008880402",
            )
            wdir = root / "workdir"
            run_dir = wdir / "run"
            env = dict(os.environ)
            env["CRE_CREDIT_CACHE"] = str(cdir)
            env["CRE_CREDIT_WORKDIR"] = str(wdir)

            p_fetch = subprocess.run(
                [sys.executable, "tools/fetch.py", "loan", "8880402", "10", "--offline"],
                cwd=REPO, env=env, capture_output=True, text=True,
            )
            self.assertEqual(p_fetch.returncode, 0, p_fetch.stderr)

            # 1. Malformed rows.json
            (run_dir / "rows.json").write_text("{broken", encoding="utf-8")
            self._plant_stale_outputs(run_dir)
            proc = subprocess.run(
                [sys.executable, "tools/check.py"],
                cwd=REPO, env=env, capture_output=True, text=True,
            )
            self._assert_clean_fail(proc, run_dir, "check", "malformed rows.json")

            # 2. Unknown SEC code in XML
            (run_dir / "rows.json").write_text(
                json.dumps({"mode": "loan", "asset": "10", "rows": []}),
                encoding="utf-8",
            )
            xml_file = sorted((run_dir / "sources" / "abs").glob("*.xml"))[-1]
            xml_file.write_text(
                xml_file.read_text(encoding="utf-8").replace(
                    "<mostRecentDebtServiceCoverageCode>F</mostRecentDebtServiceCoverageCode>",
                    "<mostRecentDebtServiceCoverageCode>ZZ</mostRecentDebtServiceCoverageCode>",
                ),
                encoding="utf-8",
            )
            self._plant_stale_outputs(run_dir)
            proc = subprocess.run(
                [sys.executable, "tools/check.py"],
                cwd=REPO, env=env, capture_output=True, text=True,
            )
            self._assert_clean_fail(proc, run_dir, "check", "unknown code ZZ")

            # 3. Unreadable XML
            xml_file.write_text("<not valid xml", encoding="utf-8")
            self._plant_stale_outputs(run_dir)
            proc = subprocess.run(
                [sys.executable, "tools/check.py"],
                cwd=REPO, env=env, capture_output=True, text=True,
            )
            self._assert_clean_fail(proc, run_dir, "check", "not readable")

    def test_finish_exit1_paths_leave_no_outputs(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            cdir = build_cache(
                root, "8880403", "Synthetic Trust B4 Finish",
                [("10", base_loan_fields(), [base_prop_fields()])],
                acc_prefix="0008880403",
            )
            wdir = root / "workdir"
            run_dir = wdir / "run"
            env = dict(os.environ)
            env["CRE_CREDIT_CACHE"] = str(cdir)
            env["CRE_CREDIT_WORKDIR"] = str(wdir)

            p_fetch = subprocess.run(
                [sys.executable, "tools/fetch.py", "loan", "8880403", "10", "--offline"],
                cwd=REPO, env=env, capture_output=True, text=True,
            )
            self.assertEqual(p_fetch.returncode, 0, p_fetch.stderr)
            (run_dir / "rows.json").write_text(
                json.dumps({"mode": "loan", "asset": "10", "rows": []}),
                encoding="utf-8",
            )
            p_check = subprocess.run(
                [sys.executable, "tools/check.py"],
                cwd=REPO, env=env, capture_output=True, text=True,
            )
            self.assertEqual(p_check.returncode, 0, p_check.stderr)

            # 1. Missing data.csv with stale calcs.csv and handoff.md present
            (run_dir / "data.csv").unlink()
            (run_dir / "calcs.csv").write_text("stale\n", encoding="utf-8")
            (run_dir / "handoff.md").write_text("stale\n", encoding="utf-8")
            proc = subprocess.run(
                [sys.executable, "tools/finish.py"],
                cwd=REPO, env=env, capture_output=True, text=True,
            )
            self._assert_clean_fail(proc, run_dir, "finish", "data.csv missing")

            # 2. Malformed checked.json with stale outputs present
            (run_dir / "checked.json").write_text("{bad", encoding="utf-8")
            self._plant_stale_outputs(run_dir)
            proc = subprocess.run(
                [sys.executable, "tools/finish.py"],
                cwd=REPO, env=env, capture_output=True, text=True,
            )
            self._assert_clean_fail(proc, run_dir, "finish", "malformed checked.json")


if __name__ == "__main__":
    unittest.main()
