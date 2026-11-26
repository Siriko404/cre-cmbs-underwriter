"""B2 / RD-1 & RD-3: SKILL.md carries caveman ultra verbatim and round-2-only checked.json rules."""

from __future__ import annotations

import unittest

from tests import test_skill_caveman as caveman
from tests import test_skill_md as pinned


class Rd1Rd3PromptTests(unittest.TestCase):
    def test_rd1_verbatim_single_line_rules_in_skill_md(self):
        text = pinned._skill_text()
        for phrase in (
            "Verbatim single-line rule:",
            "Never join text across two lines.",
            "non-breaking space",
            "curly quotes",
            "ligatures",
            "reordering columns",
        ):
            with self.subTest(phrase=phrase):
                self.assertIn(phrase, text)

    def test_rd3_checked_json_round2_only_in_skill_md(self):
        text = pinned._skill_text()
        self.assertIn("`cre-credit/run/checked.json` exists only in round 2", text)
        self.assertIn("never open `checked.json` or `rows.json` in round 1", text)

    def test_caveman_ultra_preserved(self):
        prose = caveman.caveman_prose(pinned._skill_text())
        hits = [
            match.group(0)
            for match in caveman.ARTICLES_AND_FILLER.finditer(prose)
        ]
        self.assertEqual(hits, [])


if __name__ == "__main__":
    unittest.main()
