"""B2 / RD-2: CHECK fails closed cleanly on empty, truncated, invalid, or missing rows.json."""

from __future__ import annotations

import os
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


class Rd2RowsJsonFailClosedTests(unittest.TestCase):
    def _fetch_loan(self, root: Path) -> tuple[Path, dict]:
        cdir = build_cache(
            root,
            "8880201",
            "Synthetic Trust RD2",
            [("10", base_loan_fields(), [base_prop_fields()])],
            acc_prefix="0008880201",
        )
        wdir = root / "workdir"
        wdir.mkdir(parents=True, exist_ok=True)
        env = dict(os.environ)
        env["CRE_CREDIT_CACHE"] = str(cdir)
        env["CRE_CREDIT_WORKDIR"] = str(wdir)
        proc = subprocess.run(
            [sys.executable, "tools/fetch.py", "loan", "8880201", "10", "--offline"],
            cwd=REPO, env=env,
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        return wdir / "run", env

    def test_empty_truncated_invalid_and_missing_rows_json_fail_closed(self):
        cases = [
            ("empty", b"", "malformed rows.json"),
            ("truncated", b'{"mode": "loan", "asset": "10", "rows": [{"id":', "malformed rows.json"),
            ("non_object", b"[]", "malformed rows.json"),
            ("rows_not_list", b'{"mode": "loan", "asset": "10", "rows": "bad"}', "malformed rows.json"),
            ("row_not_dict", b'{"mode": "loan", "asset": "10", "rows": [123]}', "malformed rows.json"),
            ("invalid_utf8", b"\xff\xfe\x00\x01", "malformed rows.json"),
            ("missing", None, "rows.json missing"),
        ]
        for label, payload, expected_reason in cases:
            with self.subTest(case=label):
                with tempfile.TemporaryDirectory() as tmp:
                    run_dir, env = self._fetch_loan(Path(tmp))
                    # Plant stale outputs to confirm CHECK deletes them on exit 1
                    for name in failclosed.OUTPUTS:
                        (run_dir / name).write_text("stale\n", encoding="utf-8")
                    rows_path = run_dir / "rows.json"
                    if payload is None:
                        rows_path.unlink(missing_ok=True)
                    else:
                        rows_path.write_bytes(payload)
                    proc = subprocess.run(
                        [sys.executable, "tools/check.py"],
                        cwd=REPO, env=env,
                        stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
                    )
                    self.assertEqual(proc.returncode, 1, proc.stderr)
                    self.assertNotIn("Traceback", proc.stderr)
                    self.assertIn(expected_reason, proc.stderr)
                    failed = (run_dir / "FAILED.md").read_text(encoding="utf-8")
                    self.assertIn("- step: check\n", failed)
                    self.assertIn(expected_reason, failed)
                    for name in failclosed.OUTPUTS:
                        self.assertFalse((run_dir / name).exists(), f"{label}: {name} left behind")


if __name__ == "__main__":
    unittest.main()
