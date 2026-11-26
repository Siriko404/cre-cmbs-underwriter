"""B3: FINISH exits 1 on untagged or mismatched handoff figures and exits 0 on all 5 recorded loans."""

from __future__ import annotations

import contextlib
import csv
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest import mock

from crecredit import check_steps, failclosed, fetch_steps, finish_steps, handoff, paths
from tests.fixtures.synthetic.make_synthetic_loan import (
    REPO,
    base_loan_fields,
    base_prop_fields,
    build_cache,
)
from tests.test_recorded_loans import AS_OF, CASES as RECORDED_CASES, FIXTURES

NOW = datetime(2026, 11, 26, 12, 0, 0, tzinfo=timezone.utc)


def _prepare_checked_run(root: Path):
    cdir = build_cache(
        root,
        "8880301",
        "Synthetic Trust B3",
        [("10", base_loan_fields(), [base_prop_fields()])],
        acc_prefix="0008880301",
    )
    wdir = root / "workdir"
    wdir.mkdir(parents=True, exist_ok=True)
    prev_cache = os.environ.get("CRE_CREDIT_CACHE")
    prev_work = os.environ.get("CRE_CREDIT_WORKDIR")
    os.environ["CRE_CREDIT_CACHE"] = str(cdir)
    os.environ["CRE_CREDIT_WORKDIR"] = str(wdir)
    try:
        with contextlib.redirect_stdout(io.StringIO()):
            fetch_steps.run(["loan", "8880301", "10", "--offline"], now=NOW)
        run_dir = paths.run_dir()
        (run_dir / "rows.json").write_text(
            json.dumps({"mode": "loan", "asset": "10", "rows": []}),
            encoding="utf-8",
        )
        with contextlib.redirect_stdout(io.StringIO()):
            check_steps.run()
        return run_dir, prev_cache, prev_work
    except Exception:
        if prev_cache is None:
            os.environ.pop("CRE_CREDIT_CACHE", None)
        else:
            os.environ["CRE_CREDIT_CACHE"] = prev_cache
        if prev_work is None:
            os.environ.pop("CRE_CREDIT_WORKDIR", None)
        else:
            os.environ["CRE_CREDIT_WORKDIR"] = prev_work
        raise


def _restore_env(prev_cache, prev_work):
    if prev_cache is None:
        os.environ.pop("CRE_CREDIT_CACHE", None)
    else:
        os.environ["CRE_CREDIT_CACHE"] = prev_cache
    if prev_work is None:
        os.environ.pop("CRE_CREDIT_WORKDIR", None)
    else:
        os.environ["CRE_CREDIT_WORKDIR"] = prev_work


class B3HandoffFiguresTests(unittest.TestCase):
    def test_finish_exits_1_on_untagged_handoff_number(self):
        with tempfile.TemporaryDirectory() as tmp:
            run_dir, prev_cache, prev_work = _prepare_checked_run(Path(tmp))
            try:
                original = finish_steps.RENDERERS["loan"]

                def inject_untagged(data_rows, calcs_rows, request):
                    return original(data_rows, calcs_rows, request) + "\nExtra untagged figure 4.25x.\n"

                out, err = io.StringIO(), io.StringIO()
                with mock.patch.dict(finish_steps.RENDERERS, {"loan": inject_untagged}):
                    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                        code = failclosed.main_wrapper("finish", lambda: finish_steps.run(now=NOW), run_dir)

                self.assertEqual(code, 1, err.getvalue())
                self.assertIn("uncited number 4.25x", err.getvalue())
                failed = (run_dir / "FAILED.md").read_text(encoding="utf-8")
                self.assertIn("uncited number 4.25x", failed)
                for name in failclosed.OUTPUTS:
                    self.assertFalse((run_dir / name).exists(), f"{name} left behind")
            finally:
                _restore_env(prev_cache, prev_work)

    def test_finish_exits_1_on_mismatched_tagged_number(self):
        with tempfile.TemporaryDirectory() as tmp:
            run_dir, prev_cache, prev_work = _prepare_checked_run(Path(tmp))
            try:
                original = finish_steps.RENDERERS["loan"]

                def inject_mismatch(data_rows, calcs_rows, request):
                    return original(data_rows, calcs_rows, request) + "\nTampered DSCR 9.99x [L10_dscr].\n"

                out, err = io.StringIO(), io.StringIO()
                with mock.patch.dict(finish_steps.RENDERERS, {"loan": inject_mismatch}):
                    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                        code = failclosed.main_wrapper("finish", lambda: finish_steps.run(now=NOW), run_dir)

                self.assertEqual(code, 1, err.getvalue())
                self.assertIn("mismatch 9.99x vs L10_dscr=", err.getvalue())
                failed = (run_dir / "FAILED.md").read_text(encoding="utf-8")
                self.assertIn("mismatch 9.99x vs L10_dscr=", failed)
                for name in failclosed.OUTPUTS:
                    self.assertFalse((run_dir / name).exists(), f"{name} left behind")
            finally:
                _restore_env(prev_cache, prev_work)

    def test_five_recorded_loans_exit_0_and_audit_clean(self):
        self.assertEqual(len(RECORDED_CASES), 5)
        for case in RECORDED_CASES:
            with self.subTest(tag=case["tag"]):
                with tempfile.TemporaryDirectory() as tmp:
                    work = Path(tmp) / "cre-credit"
                    env = os.environ.copy()
                    env["CRE_CREDIT_WORKDIR"] = str(work)
                    env["CRECREDIT_HTTP_REPLAY"] = str(FIXTURES)

                    def run_tool(*args):
                        return subprocess.run(
                            [sys.executable, *args],
                            cwd=REPO, env=env, capture_output=True, text=True,
                        )

                    p_fetch = run_tool(
                        "tools/fetch.py", "loan", case["cik"], case["asset"], "--as-of", AS_OF
                    )
                    self.assertEqual(p_fetch.returncode, 0, p_fetch.stderr)

                    run_dir = work / "run"
                    rows_src = FIXTURES / "readings" / f"{case['tag']}.json"
                    if rows_src.is_file():
                        shutil.copy2(rows_src, run_dir / "rows.json")
                    else:
                        (run_dir / "rows.json").write_text(
                            json.dumps({"mode": "loan", "asset": case["asset"], "rows": []}),
                            encoding="utf-8",
                        )

                    p_check = run_tool("tools/check.py")
                    self.assertEqual(p_check.returncode, 0, p_check.stderr)
                    checked = json.loads((run_dir / "checked.json").read_text(encoding="utf-8"))
                    if checked.get("set_aside"):
                        p_check2 = run_tool("tools/check.py")
                        self.assertEqual(p_check2.returncode, 0, p_check2.stderr)

                    p_finish = run_tool("tools/finish.py")
                    self.assertEqual(p_finish.returncode, 0, p_finish.stderr)

                    with (run_dir / "data.csv").open(newline="", encoding="utf-8") as fh:
                        data_rows = list(csv.DictReader(fh))
                    with (run_dir / "calcs.csv").open(newline="", encoding="utf-8") as fh:
                        calcs_rows = list(csv.DictReader(fh))
                    page = (run_dir / "handoff.md").read_text(encoding="utf-8")
                    self.assertEqual(handoff.audit(page, data_rows, calcs_rows), [])


if __name__ == "__main__":
    unittest.main()
