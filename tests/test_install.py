"""INS-01 and INS-03 installer unit tests."""

from __future__ import annotations

import os
import shutil
import stat
import subprocess
import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from tests.helpers import repo_root


def _chmod_tree(root: Path, *, writable: bool) -> None:
    for path in (root, *root.rglob("*")):
        mode = stat.S_IMODE(path.stat().st_mode)
        if writable:
            path.chmod(mode | stat.S_IWUSR)
        else:
            path.chmod(mode & ~(stat.S_IWUSR | stat.S_IWGRP | stat.S_IWOTH))


def _run_installer(args: list[str], *, cwd: Path, env: dict[str, str]) -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, str(cwd / "install.py"), *args],
        cwd=str(cwd),
        env=env,
        capture_output=True,
        text=True,
    )


class InstallerTests(unittest.TestCase):
    def _base_env(self, home: Path) -> dict[str, str]:
        env = dict(os.environ)
        env["HOME"] = str(home)
        env["CRE_CREDIT_IN_INSTALL_CHECK"] = "1"
        env.pop("SEC_CONTACT", None)
        env.pop("CRE_CREDIT_CACHE", None)
        return env

    def test_check_passes_clean(self):
        with TemporaryDirectory() as tmp:
            env = self._base_env(Path(tmp))
            proc = _run_installer(["--check"], cwd=repo_root(), env=env)
            self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
            self.assertIn("INSTALL SUMMARY", proc.stdout)
            self.assertIn("PASS: smoke_loan_offline", proc.stdout)
            self.assertIn("PASS: smoke_property_offline", proc.stdout)
            self.assertIn("PASS: smoke_market_offline", proc.stdout)
            self.assertNotIn("FAIL:", proc.stdout)

    def test_check_fails_on_corrupt_cache(self):
        with TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            repo_copy = tmp_path / "repo_copy"
            shutil.copytree(
                repo_root(),
                repo_copy,
                ignore=shutil.ignore_patterns(".git", "__pycache__", "*.pyc"),
            )
            target = repo_copy / "cache" / "property" / "usd_office.json"
            _chmod_tree(repo_copy, writable=True)
            data = target.read_bytes()
            target.write_bytes(data + b" ")

            env = self._base_env(tmp_path / "home")
            proc = _run_installer(["--check"], cwd=repo_copy, env=env)
            self.assertEqual(proc.returncode, 1, proc.stdout + proc.stderr)
            self.assertIn("INSTALL SUMMARY", proc.stdout)
            self.assertIn("FAIL: cache_integrity", proc.stdout)

    def test_uninstall_only_skill_dirs(self):
        with TemporaryDirectory() as tmp:
            home = Path(tmp)
            env = self._base_env(home)
            proc = _run_installer(["--agents", "claude"], cwd=repo_root(), env=env)
            self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)

            skill_dir = home / ".claude" / "skills" / "cre-credit"
            self.assertTrue((skill_dir / "SKILL.md").is_file())

            sibling = home / ".claude" / "skills" / "other_user_file.txt"
            sibling.write_text("keep me\n", encoding="utf-8")

            contact_dir = home / ".config" / "cre-credit"
            contact_dir.mkdir(parents=True, exist_ok=True)
            contact_file = contact_dir / "contact.txt"
            contact_file.write_text("Jane Doe <jane@domain.org>", encoding="utf-8")

            # Also create an opencode dir without SKILL.md that must NOT be removed
            non_skill = home / ".config" / "opencode" / "skills" / "cre-credit"
            non_skill.mkdir(parents=True, exist_ok=True)
            marker = non_skill / "notes.txt"
            marker.write_text("not a skill\n", encoding="utf-8")

            proc_u = _run_installer(["--uninstall", "--agents", "claude,opencode"], cwd=repo_root(), env=env)
            self.assertEqual(proc_u.returncode, 0, proc_u.stdout + proc_u.stderr)
            self.assertFalse(skill_dir.exists())
            self.assertTrue(sibling.is_file())
            self.assertTrue(contact_file.is_file())
            self.assertTrue(marker.is_file())

    def test_uninstall_from_readonly_source(self):
        with TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            repo_copy = tmp_path / "repo_copy"
            shutil.copytree(
                repo_root(),
                repo_copy,
                ignore=shutil.ignore_patterns(".git", "__pycache__", "*.pyc"),
            )
            _chmod_tree(repo_copy, writable=False)

            home = tmp_path / "home"
            env = self._base_env(home)
            proc = _run_installer(["--agents", "claude"], cwd=repo_copy, env=env)
            self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)

            skill_dir = home / ".claude" / "skills" / "cre-credit"
            self.assertTrue((skill_dir / "SKILL.md").is_file())

            proc_u = _run_installer(
                ["--uninstall", "--agents", "claude"], cwd=repo_copy, env=env
            )
            self.assertEqual(proc_u.returncode, 0, proc_u.stdout + proc_u.stderr)
            self.assertFalse(skill_dir.exists())

    def test_bad_args_exit2(self):
        with TemporaryDirectory() as tmp:
            env = self._base_env(Path(tmp))
            p1 = _run_installer(["--no-such-option"], cwd=repo_root(), env=env)
            self.assertEqual(p1.returncode, 2)
            p2 = _run_installer(["--agents", "unknown_agent"], cwd=repo_root(), env=env)
            self.assertEqual(p2.returncode, 2)

    def test_contact_flag_no_echo(self):
        canary = "Canary User <canary@example.org>"
        with TemporaryDirectory() as tmp:
            home = Path(tmp)
            env = self._base_env(home)
            proc = _run_installer(
                ["--contact", canary, "--agents", "claude"],
                cwd=repo_root(),
                env=env,
            )
            self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
            self.assertNotIn("Canary User", proc.stdout)
            self.assertNotIn("canary@example.org", proc.stdout)
            self.assertNotIn("Canary User", proc.stderr)
            self.assertNotIn("canary@example.org", proc.stderr)
            contact_file = home / ".config" / "cre-credit" / "contact.txt"
            self.assertTrue(contact_file.is_file())
            self.assertEqual(contact_file.read_text(encoding="utf-8"), canary)
            mode = stat.S_IMODE(contact_file.stat().st_mode)
            self.assertEqual(mode, 0o600)

    def test_skip_model_prints_note(self):
        with TemporaryDirectory() as tmp:
            home = Path(tmp)
            env = self._base_env(home)
            proc = _run_installer(["--skip-model", "--agents", "claude"], cwd=repo_root(), env=env)
            self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
            self.assertIn("no model in /cre-credit", proc.stdout)

    def test_default_agent_fallback(self):
        with TemporaryDirectory() as tmp:
            home = Path(tmp)
            env = self._base_env(home)
            env["PATH"] = str(home / "empty_bin")
            proc = _run_installer([], cwd=repo_root(), env=env)
            self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
            self.assertIn("defaulting to claude", proc.stdout)
            self.assertTrue((home / ".claude" / "skills" / "cre-credit" / "SKILL.md").is_file())


if __name__ == "__main__":
    unittest.main()
