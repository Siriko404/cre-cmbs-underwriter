"""GITIGNORE: .gitignore ignores only the top-level /cre-credit/ run folder, not skills/cre-credit/SKILL.md."""

from __future__ import annotations

import subprocess
import unittest

from tests.helpers import repo_root


class GitignoreSkillTests(unittest.TestCase):
    def test_skill_md_is_not_ignored(self):
        root = repo_root()
        proc = subprocess.run(
            ["git", "check-ignore", "--no-index", "skills/cre-credit/SKILL.md"],
            cwd=root,
            capture_output=True,
            text=True,
        )
        self.assertNotEqual(
            proc.returncode, 0,
            "skills/cre-credit/SKILL.md must not be ignored by .gitignore: " + proc.stdout,
        )

    def test_top_level_run_folder_is_ignored(self):
        root = repo_root()
        proc = subprocess.run(
            ["git", "check-ignore", "--no-index", "cre-credit/run/request.json"],
            cwd=root,
            capture_output=True,
            text=True,
        )
        self.assertEqual(
            proc.returncode, 0,
            "top-level cre-credit/ run folder must be ignored by .gitignore",
        )


if __name__ == "__main__":
    unittest.main()
