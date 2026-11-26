"""REPLAY-T: end-to-end FETCH, CHECK and FINISH regression tests on recorded SEC loans."""

from __future__ import annotations

import csv
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from decimal import Decimal as D
from pathlib import Path

from tests.helpers import repo_root

FIXTURES = repo_root() / "tests" / "fixtures" / "recorded_loans"
AS_OF = "2026-11-26"
TOL = D("1e-9")

CASES = [
    {
        "tag": "b20b17-31",
        "kind": "whole loan, one-property",
        "cik": "1802215",
        "asset": "31",
        "measures": {
            "ltv": D("0.5405405405405405405405405405"),
            "dscr": D("2.784592830027445004992291767"),
            "dscr_uw": D("3.07"),
            "occupancy": D("1"),
            "occupancy_uw": D("1"),
            "debt_yield": D("0.1027669633333333333333333333"),
        },
        "months": {
            "202608": ("not raised",) * 7,
            "202609": ("not raised",) * 7,
            "202610": ("not raised",) * 7,
        },
        "outcome": "renew / refinance as proposed",
        "rule_line": D("7"),
    },
    {
        "tag": "b20b17-11",
        "kind": "split loan (PP), one-property",
        "cik": "1802215",
        "asset": "11",
        "measures": {
            "ltv": "not computed (split, amortizing or modified)",
            "dscr": D("2.408006583211123897518559909"),
            "dscr_uw": D("2.12"),
            "occupancy": D("0.7202"),
            "occupancy_uw": D("0.776"),
            "debt_yield": "not computed (annualization unclear)",
        },
        "months": {
            "202608": ("raised", "raised", "raised", "not raised", "not raised", "not raised", "raised"),
            "202609": ("raised", "raised", "raised", "not raised", "not raised", "not raised", "raised"),
            "202610": ("not raised", "not raised", "not raised", "not raised", "not raised", "not raised", "raised"),
        },
        "outcome": "watch-list",
        "rule_line": D("5"),
    },
    {
        "tag": "b20b17-13",
        "kind": "liquidated whole loan, one-property",
        "cik": "1802215",
        "asset": "13",
        "measures": {
            "ltv": "not computed (property value missing)",
            "dscr": "not computed (no DSCR indicator code)",
            "dscr_uw": D("2.06"),
            "occupancy": "not computed (no DSCR indicator code)",
            "occupancy_uw": D("1"),
            "debt_yield": "not computed (annualization unclear)",
        },
        "months": {
            "202608": ("not graded (liquidated)",) * 7,
            "202609": ("not graded (liquidated)",) * 7,
            "202610": ("not graded (liquidated)",) * 7,
        },
        "outcome": "not graded (liquidated)",
        "rule_line": D("1"),
    },
    {
        "tag": "gc40-13",
        "kind": "F-H4 loan, 4-property consolidated whole loan",
        "cik": "1778232",
        "asset": "13",
        "measures": {
            "ltv": D("0.6998290598290598290598290598"),
            "dscr": D("1.952286324220182644959439033"),
            "dscr_uw": D("0"),
            "occupancy": D("1"),
            "occupancy_uw": D("1"),
            "debt_yield": "not computed (unannualized sub-12-month NOI)",
        },
        "months": {
            "202609": ("not raised",) * 7,
            "202610": ("not raised",) * 7,
            "202611": ("not raised",) * 7,
        },
        "outcome": "refinance with conditions",
        "rule_line": D("6"),
    },
    {
        "tag": "bnk28-16-002",
        "kind": "hyphenated asset number, one-property, F-H1 loan",
        "cik": "1822166",
        "asset": "16-002",
        "measures": {
            "ltv": "not computed (split status unknown)",
            "dscr": "not computed (debt service is zero or missing)",
            "dscr_uw": "not computed (underwritten DSCR missing)",
            "occupancy": D("0.86"),
            "occupancy_uw": D("0.91"),
            "debt_yield": "not computed (split status unknown)",
        },
        "months": {
            "202608": ("not reported", "not reported", "not raised", "not reported", "not reported", "not raised", "not raised"),
            "202609": ("not reported", "not reported", "not raised", "not reported", "not reported", "not raised", "not raised"),
            "202610": ("not reported", "not reported", "not raised", "not reported", "not reported", "not raised", "not raised"),
        },
        "outcome": "not completed (data missing)",
        "rule_line": D("3"),
    },
]


class RecordedLoansReplayTests(unittest.TestCase):
    def _run_loan(self, case: dict) -> dict[str, dict]:
        root = repo_root()
        with tempfile.TemporaryDirectory() as tmp:
            work = Path(tmp) / "cre-credit"
            env = os.environ.copy()
            env["CRE_CREDIT_WORKDIR"] = str(work)
            env["CRECREDIT_HTTP_REPLAY"] = str(FIXTURES)

            def run_tool(*args):
                return subprocess.run(
                    [sys.executable, *args],
                    cwd=root,
                    env=env,
                    capture_output=True,
                    text=True,
                )

            p_fetch = run_tool(
                "tools/fetch.py", "loan", case["cik"], case["asset"],
                "--as-of", AS_OF,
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

            with (run_dir / "calcs.csv").open(newline="", encoding="utf-8") as fh:
                return {row["id"]: row for row in csv.DictReader(fh)}

    def test_recorded_loans_match_spec_values(self):
        for case in CASES:
            with self.subTest(tag=case["tag"], kind=case["kind"]):
                calcs = self._run_loan(case)
                prefix = "L" + case["asset"]
                for key, expected in case["measures"].items():
                    row = calcs[f"{prefix}_{key}"]
                    if isinstance(expected, D):
                        self.assertNotEqual(row["value"], "", f"{case['tag']} {key} missing value")
                        self.assertLessEqual(
                            abs(D(row["value"]) - expected),
                            max(TOL, TOL * abs(expected)),
                            f"{case['tag']} {key}: got {row['value']}, expected {expected}",
                        )
                    else:
                        self.assertEqual(row["value"], "", f"{case['tag']} {key} expected note")
                        self.assertEqual(row["note"], expected, f"{case['tag']} {key}")

                for month, expected_flags in case["months"].items():
                    label = calcs.get(f"{prefix}_label_M{month}")
                    if label is not None:
                        for i, exp in enumerate(expected_flags, 1):
                            self.assertEqual(label["note"], exp, f"{case['tag']} M{month} F{i}")
                    else:
                        for i, exp in enumerate(expected_flags, 1):
                            row = calcs[f"{prefix}_F{i}_M{month}"]
                            self.assertEqual(row["note"], exp, f"{case['tag']} M{month} F{i}")

                self.assertEqual(calcs[f"{prefix}_outcome"]["note"], case["outcome"])
                self.assertEqual(D(calcs[f"{prefix}_rule_line"]["value"]), case["rule_line"])


if __name__ == "__main__":
    unittest.main()
