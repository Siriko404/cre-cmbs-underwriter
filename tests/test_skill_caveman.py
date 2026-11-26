"""SKILL.md agent-loaded prose is caveman ultra: no articles, no filler words.

Literals that other tests pin byte-exact (security rules, honest claim, interview questions, report lines,
step order, the `value` rule), code blocks and inline code stay untouched and are removed before the check.
"""

from __future__ import annotations

import re
import unittest

from crecredit.property_mode import QUESTIONS
from tests import test_skill_md as pinned

ARTICLES_AND_FILLER = re.compile(
    r"\b(the|a|an|just|really|basically|actually|simply|please|sure|certainly)\b", re.IGNORECASE
)
PINNED_EXTRA = [
    "FETCH, READ (loan only), CHECK, FINISH, REPORT",
    "READ (the interview), FETCH, CHECK, FINISH, REPORT",
    "`value` — `parse_printed(printed) * scale` for numeric rows, `null` otherwise; never omit it.",
    "one at a time",  # pinned by test_skill_md.test_interview_rules
]


def caveman_prose(text: str) -> str:
    text = re.sub(r"```.*?```", " ", text, flags=re.DOTALL)
    literals = list(pinned.SECURITY_RULES) + [pinned.HONEST_CLAIM] + [q for _, q in QUESTIONS]
    literals += list(pinned.REPORT_LINES) + PINNED_EXTRA
    for literal in sorted(literals, key=len, reverse=True):
        text = text.replace(literal, " ")
    return re.sub(r"`[^`\n]*`", " ", text)


class SkillCavemanTests(unittest.TestCase):
    def test_prose_has_no_articles_or_filler(self):
        prose = caveman_prose(pinned._skill_text())
        hits = []
        for number, line in enumerate(prose.splitlines(), 1):
            for match in ARTICLES_AND_FILLER.finditer(line):
                hits.append("%d: %s | %s" % (number, match.group(0), line.strip()[:90]))
        self.assertEqual(hits, [])

    def test_pinned_literals_still_present(self):
        text = pinned._skill_text()
        for literal in PINNED_EXTRA:
            with self.subTest(literal=literal):
                self.assertIn(literal, text)


if __name__ == "__main__":
    unittest.main()
