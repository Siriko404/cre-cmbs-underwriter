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
_ANNEX_NEXT = re.compile(r"^(ANNEX|Annex) [B-Z]\b", re.IGNORECASE)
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


def _first_header(lines: list[str]) -> int | None:
    candidates = [i for i, line in enumerate(lines) if _is_header(line)]
    return next(
        (i for i in candidates if _followed_by_one(lines, i)),
        candidates[-1] if candidates else None,
    )


def _annex_end(lines: list[str], start: int) -> int:
    return next(
        (
            i for i in range(start + 1, len(lines))
            if _ANNEX_NEXT.match(lines[i])
        ),
        len(lines),
    )


def _header_indices(lines: list[str]) -> list[int]:
    first = _first_header(lines)
    if first is None:
        return []
    end = _annex_end(lines, first)
    return [i for i in range(first, end) if _is_header(lines[i])]


def _expected_chunks(lines: list[str], asset: str) -> list[tuple[int, int, list[str]]]:
    headers = _header_indices(lines)
    if not headers:
        return []
    end = _annex_end(lines, headers[0])
    chunks: list[tuple[int, int, list[str]]] = []
    for position, header in enumerate(headers):
        stop = headers[position + 1] if position + 1 < len(headers) else end
        own = None
        i = header + 1
        while i < stop and _is_row(lines[i]):
            if _first_cell(lines[i]) == asset:
                own = i
                break
            i += 1
        if own is None:
            continue
        continuations: list[str] = []
        j = own + 1
        while (
            j < stop
            and _is_row(lines[j])
            and _first_cell(lines[j]) == ""
        ):
            continuations.append(lines[j])
            j += 1
        chunks.append((header, own, continuations))
    return chunks


def _passages(text: str) -> list[list[str]]:
    result: list[list[str]] = []
    for line in text.splitlines():
        if line.startswith("## P"):
            result.append([])
            continue
        match = _BODY.match(line)
        if match is not None and result:
            result[-1].append(match.group(1))
    return result


def _annex_passages(text: str) -> list[list[str]]:
    return [
        body for body in _passages(text)
        if body and _is_header(body[0])
    ]


def _chunk_body(lines: list[str], chunk: tuple[int, int, list[str]]) -> list[str]:
    header, own, continuations = chunk
    return [lines[header], lines[own]] + continuations


class RealCacheCutTests(unittest.TestCase):
    def _cached_cases(self):
        index = json.loads((CACHE / "index.json").read_text(encoding="utf-8"))
        for cik, trust in index["trusts"].items():
            latest = max(trust["filings"], key=lambda item: item["filing_date"])
            xml = (CACHE / latest["file"]).read_text(encoding="utf-8")
            assets = re.findall(
                r"<assetNumber>\s*([^<\s]+)\s*</assetNumber>", xml
            )
            lines = (CACHE / trust["prospectus_lines"]).read_text(
                encoding="utf-8"
            ).splitlines()
            yield cik, lines, assets

    def test_every_cached_asset_has_annex_row(self):
        checked = 0
        expected = 0
        for cik, lines, assets in self._cached_cases():
            expected += len(assets)
            for asset in assets:
                with self.subTest(cik=cik, asset=asset):
                    chunks = _expected_chunks(lines, asset)
                    self.assertTrue(chunks, "no annex chunk holds a row")
                    bodies = _annex_passages(prospectus.cut(lines, asset))
                    for chunk in chunks:
                        self.assertIn(_chunk_body(lines, chunk), bodies)
                    checked += 1
        self.assertGreater(expected, 0)
        self.assertEqual(checked, expected)

    def test_every_chunk_row_cut(self):
        checked = 0
        asset6_bodies = None
        for cik, lines, assets in self._cached_cases():
            for asset in assets:
                with self.subTest(cik=cik, asset=asset):
                    chunks = _expected_chunks(lines, asset)
                    bodies = _annex_passages(prospectus.cut(lines, asset))
                    self.assertEqual(
                        bodies, [_chunk_body(lines, chunk) for chunk in chunks],
                        "expected one annex passage per chunk with a row",
                    )
                    checked += 1
                    if asset == "6":
                        asset6_bodies = bodies
        self.assertGreater(checked, 0)
        self.assertIsNotNone(asset6_bodies)
        self.assertIn([lines[8697], lines[8709]], asset6_bodies)


if __name__ == "__main__":
    unittest.main()
