"""End-to-end property mode through the three CLI steps as separate processes."""

import os
import shutil
import stat
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
ANSWERS = "tests/fixtures/property/base_ok.json"
CACHE = "tests/fixtures/cache_mini"


def _make_writable(root):
    for path in [root, *root.rglob("*")]:
        os.chmod(path, path.stat().st_mode | stat.S_IWUSR)


class PropertyCliChainTests(unittest.TestCase):
    def test_property_cli_chain(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "repo"
            shutil.copytree(
                REPO, root,
                ignore=shutil.ignore_patterns(".git", "__pycache__"),
            )
            _make_writable(root)
            env = dict(os.environ)
            env["CRE_CREDIT_CACHE"] = CACHE
            env.pop("CRE_CREDIT_WORKDIR", None)
            commands = [
                [sys.executable, "tools/fetch.py", "property", "--answers", ANSWERS, "--offline"],
                [sys.executable, "tools/check.py"],
                [sys.executable, "tools/finish.py"],
            ]
            for command in commands:
                result = subprocess.run(
                    command, cwd=root, env=env,
                    stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
                )
                self.assertEqual(
                    result.returncode, 0,
                    "command {0} failed:\nstdout:\n{1}\nstderr:\n{2}".format(
                        " ".join(command), result.stdout, result.stderr
                    ),
                )
            run_dir = root / "cre-credit" / "run"
            for name in ("handoff.md", "data.csv", "calcs.csv"):
                self.assertTrue((run_dir / name).is_file(), name)


if __name__ == "__main__":
    unittest.main()
