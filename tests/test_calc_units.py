"""Units on every numeric calcs.csv row (Task 34; NUM-02, NUM-03, REG-01)."""

from __future__ import annotations

import contextlib
import csv
import io
import os
import shutil
import stat
import subprocess
import sys
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest import mock

from crecredit import check_steps, csv_writer, fetch_steps, finish_steps, paths
from crecredit import units

REPO = Path(__file__).resolve().parents[1]
CACHE = "tests/fixtures/cache_mini"
TRUST = "9999999"
ASSET = "6"
ANSWERS = "tests/fixtures/property/base_ok.json"
NOW = datetime(2026, 11, 25, 16, 0, 0, tzinfo=timezone.utc)

PINNED_UNITS = (
    ("L6_balance", "USD"),
    ("L6_valuation", "USD"),
    ("L6_valuation_uw", "USD"),
    ("L6_noi", "USD"),
    ("L6_noi_M202610", "USD"),
    ("L6_noi_uw", "USD"),
    ("L6_ds", "USD"),
    ("L6_ds_period", "USD"),
    ("L6_annual_revenue", "USD"),
    ("L6_annual_debt_service", "USD"),
    ("L6_amount", "USD"),
    ("L6_amount_dscr", "USD"),
    ("L6_amount_ltv", "USD"),
    ("L6_amount_dy", "USD"),
    ("L6_S1_amount", "USD"),
    ("L6_S2_amount", "USD"),
    ("L6_S1_amount_dscr", "USD"),
    ("L6_S2_amount_ltv", "USD"),
    ("L6_S1_amount_dy", "USD"),
    ("L6_dscr", "x"),
    ("L6_dscr_uw", "x"),
    ("L6_noi_m10_dscr", "x"),
    ("L6_noi_m20_dscr_M202610", "x"),
    ("L6_dscr_at_amount", "x"),
    ("L6_S1_dscr_at_amount", "x"),
    ("L6_ltv", "ratio"),
    ("L6_noi_m10_ltv", "ratio"),
    ("L6_noi_m20_ltv_M202610", "ratio"),
    ("L6_debt_yield", "ratio"),
    ("L6_cap_rate", "ratio"),
    ("L6_occupancy", "ratio"),
    ("L6_occupancy_uw", "ratio"),
    ("L6_breakeven_occupancy", "ratio"),
    ("L6_noi_vs_uw", "ratio"),
    ("L6_rate", "ratio"),
    ("L6_S1_rate", "ratio"),
    ("L6_S2_rate", "ratio"),
    ("L6_S1_constant", "ratio"),
    ("L6_annualization_ratio", "ratio"),
    ("L6_rule_line", ""),
    ("prop_rule_line", ""),
    ("prop_noi", "USD"),
    ("prop_balance", "USD"),
    ("prop_noi_m10_ltv", "ratio"),
    ("prop_S1_amount", "USD"),
)


def _make_writable(root: Path) -> None:
    for path in [root, *root.rglob("*")]:
        os.chmod(path, path.stat().st_mode | stat.S_IWUSR)


def _value_formula_bytes(path: Path) -> str:
    out = io.StringIO()
    writer = csv.writer(out, lineterminator="\n")
    for row in csv_writer.read_calcs(path):
        writer.writerow([row["id"], row["value"], row["formula"]])
    return out.getvalue()


class CalcUnitTableTests(unittest.TestCase):
    def test_unit_table(self):
        for row_id, expected in PINNED_UNITS:
            with self.subTest(row_id=row_id):
                self.assertEqual(units.calc_unit(row_id, "USD"), expected)
        with self.assertRaises(ValueError) as caught:
            units.calc_unit("L6_unknown_measure", "USD")
        self.assertIn("L6_unknown_measure", str(caught.exception))


class CalcUnitsCliTests(unittest.TestCase):
    def _copy_repo(self, root: Path) -> None:
        shutil.copytree(
            REPO, root,
            ignore=shutil.ignore_patterns(".git", "__pycache__", ".task"),
        )
        _make_writable(root)

    def _environment(self) -> dict:
        env = dict(os.environ)
        env["CRE_CREDIT_CACHE"] = CACHE
        env.pop("CRE_CREDIT_WORKDIR", None)
        return env

    def _run(self, command: list[str], cwd: Path, env: dict) -> None:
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

    def _pipeline(self, root: Path, mode: str, env: dict) -> Path:
        if mode == "loan":
            self._run(["tools/fetch.py", "loan", TRUST, ASSET, "--offline"], root, env)
            run = root / "cre-credit" / "run"
            shutil.copyfile(
                run / "sources" / "rows" / "rows_L6.json", run / "rows.json"
            )
        elif mode == "watch":
            self._run(
                ["tools/fetch.py", "watch", TRUST, "--loans", ASSET, "--offline"],
                root, env,
            )
        else:
            self._run(
                ["tools/fetch.py", "property", "--answers", ANSWERS, "--offline"],
                root, env,
            )
        self._run(["tools/check.py"], root, env)
        self._run(["tools/finish.py"], root, env)
        return root / "cre-credit" / "run"

    def test_units_all_modes(self):
        with tempfile.TemporaryDirectory() as tmp:
            env = self._environment()
            for mode in ("loan", "watch", "property"):
                root = Path(tmp) / mode
                self._copy_repo(root)
                run_dir = self._pipeline(root, mode, env)
                with (run_dir / "calcs.csv").open(newline="", encoding="utf-8") as fh:
                    calcs = list(csv.DictReader(fh))
                for row in calcs:
                    if not row["value"] or row["id"].endswith("rule_line"):
                        continue
                    self.assertTrue(
                        row["unit"], "{0}: {1} has no unit".format(mode, row["id"])
                    )
                by_id = {row["id"]: row for row in calcs}
                if mode == "loan":
                    self.assertEqual(by_id["L6_dscr"]["unit"], "x")
                    self.assertEqual(by_id["L6_ltv"]["unit"], "ratio")
                    self.assertEqual(by_id["L6_noi"]["unit"], "USD")
                elif mode == "watch":
                    self.assertEqual(by_id["L6_dscr_M202610"]["unit"], "x")
                    self.assertEqual(by_id["L6_ltv_M202610"]["unit"], "ratio")
                    self.assertEqual(by_id["L6_noi_M202610"]["unit"], "USD")
                else:
                    for row_id in (
                        "prop_annual_revenue", "prop_noi", "prop_ds",
                        "prop_balance", "prop_valuation", "prop_S1_amount",
                    ):
                        self.assertEqual(by_id[row_id]["unit"], "CAD", row_id)


class CalcUnitsInProcessTests(unittest.TestCase):
    @contextlib.contextmanager
    def _env(self, workdir: Path):
        keys = ("CRE_CREDIT_WORKDIR", "CRE_CREDIT_CACHE")
        previous = {key: os.environ.get(key) for key in keys}
        os.environ["CRE_CREDIT_WORKDIR"] = str(workdir)
        os.environ["CRE_CREDIT_CACHE"] = str((REPO / CACHE).resolve())
        try:
            yield
        finally:
            for key, value in previous.items():
                if value is None:
                    os.environ.pop(key, None)
                else:
                    os.environ[key] = value

    def _pipeline(self, workdir: Path) -> Path:
        with self._env(workdir), contextlib.redirect_stdout(io.StringIO()):
            fetch_steps.run(["loan", TRUST, ASSET, "--offline"], now=NOW)
            run = paths.run_dir()
            shutil.copyfile(
                run / "sources" / "rows" / "rows_L6.json", run / "rows.json"
            )
            check_steps.run()
            finish_steps.run(NOW)
            return run

    def test_units_do_not_change_values(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            marked = self._pipeline(root / "with_units")
            with mock.patch("crecredit.units.calc_unit", return_value=""):
                stripped = self._pipeline(root / "stripped")
            self.assertNotEqual(
                (marked / "calcs.csv").read_bytes(),
                (stripped / "calcs.csv").read_bytes(),
                "the unit column did not change; control run is not meaningful",
            )
            self.assertEqual(
                _value_formula_bytes(marked / "calcs.csv"),
                _value_formula_bytes(stripped / "calcs.csv"),
            )


if __name__ == "__main__":
    unittest.main()
