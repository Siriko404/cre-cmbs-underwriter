"""Cached READ rows for the 10 REG-01 loans (lane L3a result)."""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import stat
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from tests.helpers import repo_root

ROOT = repo_root()
INDEX_PATH = ROOT / "cache" / "index.json"
CIK = "1924870"
TRUST = "CGCMT-2022-GC48"
LOANS = ("6", "7", "11", "13", "20", "23", "24", "28", "29", "30")
ROW_COUNTS = {
    "6": 8,
    "7": 7,
    "11": 5,
    "13": 7,
    "20": 7,
    "23": 4,
    "24": 8,
    "28": 3,
    "29": 6,
    "30": 7,
}
TOTAL_ROWS = 62


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _index() -> dict:
    return json.loads(INDEX_PATH.read_text(encoding="utf-8"))


def _rows_map(index: dict) -> dict:
    return index["trusts"][CIK]["rows"]


def _rows_path(relative: str) -> Path:
    direct = ROOT / "cache" / relative
    return direct if direct.is_file() else ROOT / relative


def _make_writable(root: Path) -> None:
    for path in [root, *root.rglob("*")]:
        os.chmod(path, path.stat().st_mode | stat.S_IWUSR)


def _copy_repo(root: Path) -> Path:
    shutil.copytree(
        ROOT, root,
        ignore=shutil.ignore_patterns(".git", ".task", "__pycache__"),
    )
    _make_writable(root)
    return root


def _run(command: list[str], cwd: Path, env: dict) -> subprocess.CompletedProcess:
    result = subprocess.run(
        [sys.executable, *command], cwd=cwd, env=env,
        stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
    )
    if result.returncode:
        raise AssertionError(
            "{0} exited {1}\nstdout:\n{2}\nstderr:\n{3}".format(
                " ".join(command), result.returncode, result.stdout, result.stderr
            )
        )
    return result


class CachedRowsTests(unittest.TestCase):
    def test_rows_for_ten_loans(self):
        index = _index()
        rows = _rows_map(index)
        self.assertEqual(
            set(rows), set(LOANS),
            "cache index rows must list exactly the 10 REG-01 loans",
        )
        hashes = index["sha256"]
        for asset in LOANS:
            with self.subTest(asset=asset):
                relative = rows[asset]
                self.assertEqual(
                    relative, "sec/{0}/rows_L{1}.json".format(CIK, asset)
                )
                path = _rows_path(relative)
                self.assertTrue(path.is_file(), "missing rows file: " + relative)
                self.assertIn(relative, hashes)
                self.assertEqual(hashes[relative], _sha256(path))
                payload = json.loads(path.read_text(encoding="utf-8"))
                self.assertEqual(payload["mode"], "loan")
                self.assertEqual(str(payload["asset"]), asset)
                self.assertTrue(payload["rows"])

    def test_rows_pass_check(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = _copy_repo(Path(tmp) / "repo")
            env = dict(os.environ)
            env.pop("CRE_CREDIT_WORKDIR", None)
            env.pop("CRE_CREDIT_CACHE", None)
            for asset in LOANS:
                with self.subTest(asset=asset):
                    _run(
                        ["tools/fetch.py", "loan", TRUST, asset, "--offline"],
                        root, env,
                    )
                    run = root / "cre-credit" / "run"
                    cached = run / "sources" / "rows" / (
                        "rows_L{0}.json".format(asset)
                    )
                    self.assertTrue(cached.is_file())
                    shutil.copyfile(cached, run / "rows.json")
                    _run(["tools/check.py"], root, env)
                    checked = json.loads(
                        (run / "checked.json").read_text(encoding="utf-8")
                    )
                    expected = {
                        row["id"]
                        for row in json.loads(
                            cached.read_text(encoding="utf-8")
                        )["rows"]
                    }
                    kept = set(checked["kept"])
                    self.assertTrue(
                        expected.issubset(kept),
                        "cached rows not kept for L{0}: {1}".format(
                            asset, sorted(expected - kept)
                        ),
                    )
                    self.assertEqual(checked["set_aside"], [])

    def test_rows_count(self):
        index = _index()
        rows = _rows_map(index)
        total = 0
        for asset in LOANS:
            with self.subTest(asset=asset):
                payload = json.loads(
                    _rows_path(rows[asset]).read_text(encoding="utf-8")
                )
                count = len(payload["rows"])
                self.assertEqual(count, ROW_COUNTS[asset])
                total += count
        self.assertEqual(total, TOTAL_ROWS)


if __name__ == "__main__":
    unittest.main()
