"""Loan and watch modes end to end through the three CLI steps on the mini cache."""

import csv
import os
import re
import shutil
import stat
import subprocess
import sys
import tempfile
import unittest
from decimal import Decimal
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
CACHE = "tests/fixtures/cache_mini"
TRUST = "9999999"
ASSET = "6"
DECODED_DSCR_CODE = "Full - All financial statements collected for all properties"


def _make_writable(root: Path) -> None:
    for path in [root, *root.rglob("*")]:
        os.chmod(path, path.stat().st_mode | stat.S_IWUSR)


class LoanWatchCliChainTests(unittest.TestCase):
    def _copy_repo(self, root: Path) -> None:
        shutil.copytree(
            REPO, root,
            ignore=shutil.ignore_patterns(".git", "__pycache__"),
        )
        _make_writable(root)

    def _environment(self) -> dict:
        env = dict(os.environ)
        env["CRE_CREDIT_CACHE"] = CACHE
        env.pop("CRE_CREDIT_WORKDIR", None)
        return env

    def _run(self, command: list[str], cwd: Path, env: dict) -> subprocess.CompletedProcess:
        result = subprocess.run(
            [sys.executable, *command], cwd=cwd, env=env,
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
        )
        self.assertEqual(
            result.returncode, 0,
            "command {0} failed:\nstdout:\n{1}\nstderr:\n{2}".format(
                " ".join(command), result.stdout, result.stderr
            ),
        )
        return result

    def _assert_outputs(self, run_dir: Path) -> None:
        for name in ("handoff.md", "data.csv", "calcs.csv"):
            self.assertTrue((run_dir / name).is_file(), name)

    def _loan_chain(self, root: Path, env: dict):
        self._run(
            ["tools/fetch.py", "loan", TRUST, ASSET, "--offline"], root, env
        )
        run_dir = root / "cre-credit" / "run"
        cached = run_dir / "sources" / "rows" / "rows_L6.json"
        self.assertTrue(cached.is_file(), "cached loan rows missing")
        shutil.copyfile(cached, run_dir / "rows.json")
        self._run(["tools/check.py"], root, env)
        return self._run(["tools/finish.py"], root, env), run_dir

    def _watch_chain(self, root: Path, env: dict):
        self._run(
            ["tools/fetch.py", "watch", TRUST,
             "--loans", ASSET, "--offline"],
            root, env,
        )
        run_dir = root / "cre-credit" / "run"
        self._run(["tools/check.py"], root, env)
        return self._run(["tools/finish.py"], root, env), run_dir

    @staticmethod
    def _calcs(run_dir: Path) -> dict:
        with (run_dir / "calcs.csv").open(newline="", encoding="utf-8") as handle:
            return {row["id"]: row for row in csv.DictReader(handle)}

    def test_loan_cli_chain(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "repo"
            self._copy_repo(root)
            env = self._environment()
            result, run_dir = self._loan_chain(root, env)
            self._assert_outputs(run_dir)
            self.assertTrue(
                any(
                    re.fullmatch(r"verdict: .+ \(rule line \d+\)", line)
                    for line in result.stdout.splitlines()
                ),
                "finish.py stdout: {0}".format(result.stdout),
            )
            with (run_dir / "data.csv").open(newline="", encoding="utf-8") as handle:
                data_rows = list(csv.DictReader(handle))
            code_row = next(
                (
                    row for row in data_rows
                    if row["id"] == "L6_P0_mostRecentDebtServiceCoverageCode"
                ),
                None,
            )
            self.assertIsNotNone(
                code_row,
                "data.csv is missing the property mostRecentDebtServiceCoverageCode row",
            )
            self.assertEqual(code_row["quote"], "F")
            self.assertEqual(code_row["value"], "")
            handoff = (run_dir / "handoff.md").read_text(encoding="utf-8")
            self.assertIn(
                "{0} [L6_P0_mostRecentDebtServiceCoverageCode]".format(
                    DECODED_DSCR_CODE
                ),
                handoff,
                "decoded servicer DSCR code missing from handoff.md",
            )

    def test_watch_cli_chain(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "repo"
            self._copy_repo(root)
            env = self._environment()
            result, run_dir = self._watch_chain(root, env)
            self._assert_outputs(run_dir)
            self.assertTrue(
                any(
                    re.fullmatch(r"verdict L6: .+ \(rule line \d+\)", line)
                    for line in result.stdout.splitlines()
                ),
                "finish.py stdout: {0}".format(result.stdout),
            )

    def test_loan_figures_computed(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "repo"
            self._copy_repo(root)
            result, run_dir = self._loan_chain(root, self._environment())
            self._assert_outputs(run_dir)
            calcs = self._calcs(run_dir)
            for row_id in ("L6_noi", "L6_ds", "L6_dscr", "L6_ltv", "L6_debt_yield"):
                row = calcs.get(row_id)
                self.assertIsNotNone(row, "calcs.csv missing " + row_id)
                self.assertNotEqual(row["value"], "", row_id + " is not numeric")
            self.assertNotEqual(
                calcs["L6_rule_line"]["value"], "3",
                "verdict fell to rule line 3; finish stdout: {0}".format(
                    result.stdout
                ),
            )

    def test_loan_figures_have_expected_decimal_values(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "repo"
            self._copy_repo(root)
            result, run_dir = self._loan_chain(root, self._environment())
            self._assert_outputs(run_dir)
            calcs = self._calcs(run_dir)
            expected = {
                "L6_noi": Decimal("900000"),
                "L6_ds": Decimal("600000"),
                "L6_dscr": Decimal("1.5"),
                "L6_ltv": Decimal("1000000") / Decimal("15000000"),
                "L6_debt_yield": Decimal("0.9"),
                "L6_rule_line": Decimal("6"),
            }
            for row_id, value in expected.items():
                raw = calcs[row_id]["value"]
                self.assertNotEqual(raw, "", row_id + " is not numeric")
                actual = Decimal(raw)
                self.assertLessEqual(
                    abs(actual - value), Decimal("1e-12"),
                    "{0}: expected {1}, got {2}".format(row_id, value, actual),
                )

    def test_cached_rows_match_fixture_amount(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "repo"
            self._copy_repo(root)
            result, run_dir = self._loan_chain(root, self._environment())
            self._assert_outputs(run_dir)
            with (run_dir / "data.csv").open(newline="", encoding="utf-8") as handle:
                data = {row["id"]: row for row in csv.DictReader(handle)}
            cutoff = data.get("L6_whole_cutoff_balance")
            self.assertIsNotNone(
                cutoff, "cached whole_cutoff_balance row missing from data.csv"
            )
            self.assertEqual(cutoff["quote"], "6 | Office | 1,000,000")
            self.assertEqual(cutoff["value"], "1000000")
            self.assertEqual(cutoff["locator"], "lines.txt:14")
            self.assertEqual(cutoff["class"], "filed")
            self.assertEqual(self._calcs(run_dir)["L6_balance"]["value"], cutoff["value"])

    def test_watch_three_months(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "repo"
            self._copy_repo(root)
            result, run_dir = self._watch_chain(root, self._environment())
            self._assert_outputs(run_dir)
            calcs = self._calcs(run_dir)
            months = ("202608", "202609", "202610")
            for month in months:
                for number in range(1, 8):
                    row_id = "L6_F{0}_M{1}".format(number, month)
                    self.assertIn(row_id, calcs, "calcs.csv missing " + row_id)
            self.assertNotEqual(
                calcs["L6_rule_line"]["value"], "3",
                "verdict fell to rule line 3; finish stdout: {0}".format(
                    result.stdout
                ),
            )
            handoff = (run_dir / "handoff.md").read_text(encoding="utf-8")
            self.assertIn("## Monitoring", handoff)
            monitoring = handoff.split("## Monitoring", 1)[1].split(
                "## Flag Legend", 1
            )[0]
            for number in range(1, 8):
                self.assertIn(
                    "F{0} ".format(number), monitoring,
                    "flag F{0} not printed in the monitoring table".format(number),
                )
            rows = [
                line for line in monitoring.splitlines()
                if line.startswith("| L6 |")
            ]
            self.assertEqual(len(rows), len(months), monitoring)
            self.assertEqual(
                [line.split("|")[2].strip() for line in rows],
                ["M" + month for month in months],
                monitoring,
            )


if __name__ == "__main__":
    unittest.main()
