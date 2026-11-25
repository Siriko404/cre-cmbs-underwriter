"""Prospectus cutting against the real cached 424B2 and ABS-EE XML files."""

from __future__ import annotations

import json
import re
import unittest
from pathlib import Path

from crecredit import prospectus
from tests.helpers import repo_root

ROOT = repo_root()
CACHE = ROOT / "cache"

_HEADER_LABEL = re.compile(
    r"^(?:(?:mortgage\s+)?loan\s*)?(?:#|no\.?|number|id(?:\s+(?:#|no\.?|number))?)$",
    re.IGNORECASE,
)
_BODY = re.compile(r"^\d+: (.*)$")


def _cells(line: str) -> list[str]:
    return line.split(" | ")


def _first_cell(line: str) -> str:
    return _cells(line)[0].strip()


def _is_row(line: str) -> bool:
    return " | " in line


def _is_header(line: str) -> bool:
    return (
        _is_row(line)
        and len(_cells(line)) >= 5
        and _HEADER_LABEL.match(_first_cell(line)) is not None
    )


def _followed_by_one(lines: list[str], index: int) -> bool:
    rows = [
        j for j in range(index + 1, min(index + 4, len(lines)))
        if _is_row(lines[j])
    ]
    return any(_first_cell(lines[j]) == "1" for j in rows)


def _bodies(text: str) -> list[str]:
    return [
        match.group(1)
        for line in text.splitlines()
        if (match := _BODY.match(line)) is not None
    ]


class RealCacheCutTests(unittest.TestCase):
    def test_every_cached_asset_has_annex_row(self):
        index = json.loads((CACHE / "index.json").read_text(encoding="utf-8"))
        checked = 0
        expected = 0
        for cik, trust in index["trusts"].items():
            latest = max(trust["filings"], key=lambda item: item["filing_date"])
            xml = (CACHE / latest["file"]).read_text(encoding="utf-8")
            assets = re.findall(
                r"<assetNumber>\s*([^<\s]+)\s*</assetNumber>", xml
            )
            expected += len(assets)
            lines = (CACHE / trust["prospectus_lines"]).read_text(
                encoding="utf-8"
            ).splitlines()
            header = next(
                i for i, line in enumerate(lines)
                if _is_header(line) and _followed_by_one(lines, i)
            )
            for asset in assets:
                with self.subTest(cik=cik, asset=asset):
                    text = prospectus.cut(lines, asset)
                    bodies = _bodies(text)
                    self.assertIn(
                        lines[header], bodies, "annex header line missing"
                    )
                    positions = [
                        k for k, body in enumerate(bodies)
                        if _first_cell(body) == asset
                    ]
                    self.assertEqual(
                        len(positions), 1,
                        "expected exactly one annex row for asset " + asset,
                    )
                    own = next(
                        i for i in range(header + 1, len(lines))
                        if _is_row(lines[i]) and _first_cell(lines[i]) == asset
                    )
                    continuations: list[str] = []
                    j = own + 1
                    while (
                        j < len(lines)
                        and _is_row(lines[j])
                        and _first_cell(lines[j]) == ""
                    ):
                        continuations.append(lines[j])
                        j += 1
                    position = positions[0]
                    self.assertEqual(
                        bodies[position:position + 1 + len(continuations)],
                        [lines[own]] + continuations,
                    )
                    checked += 1
        self.assertGreater(expected, 0)
        self.assertEqual(checked, expected)


if __name__ == "__main__":
    unittest.main()
