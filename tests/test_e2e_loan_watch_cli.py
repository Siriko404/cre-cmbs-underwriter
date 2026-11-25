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

    def test_loan_cli_chain(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "repo"
            self._copy_repo(root)
            env = self._environment()
            self._run(
                ["tools/fetch.py", "loan", TRUST, ASSET, "--offline"], root, env
            )
            run_dir = root / "cre-credit" / "run"
            cached = run_dir / "sources" / "rows" / "rows_L6.json"
            self.assertTrue(cached.is_file(), "cached loan rows missing")
            shutil.copyfile(cached, run_dir / "rows.json")
            self._run(["tools/check.py"], root, env)
            result = self._run(["tools/finish.py"], root, env)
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
                    if row["id"] == "L6_mostRecentDebtServiceCoverageCode"
                ),
                None,
            )
            self.assertIsNotNone(
                code_row,
                "data.csv is missing the decoded mostRecentDebtServiceCoverageCode row",
            )
            self.assertEqual(code_row["quote"], DECODED_DSCR_CODE)
            self.assertEqual(code_row["value"], "")

    def test_watch_cli_chain(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "repo"
            self._copy_repo(root)
            env = self._environment()
            self._run(
                [
                    "tools/fetch.py", "watch", TRUST,
                    "--loans", ASSET, "--offline",
                ],
                root, env,
            )
            run_dir = root / "cre-credit" / "run"
            self._run(["tools/check.py"], root, env)
            result = self._run(["tools/finish.py"], root, env)
            self._assert_outputs(run_dir)
            self.assertTrue(
                any(
                    re.fullmatch(r"verdict L6: .+ \(rule line \d+\)", line)
                    for line in result.stdout.splitlines()
                ),
                "finish.py stdout: {0}".format(result.stdout),
            )


if __name__ == "__main__":
    unittest.main()
