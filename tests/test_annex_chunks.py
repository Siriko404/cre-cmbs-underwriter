"""Annex column chunks: one passage per chunk and per-chunk column checks."""

from __future__ import annotations

import re
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import mock

from crecredit import cite, prospectus

FIXTURE = Path(__file__).resolve().parent / "fixtures" / "prospectus" / (
    "annex_chunks.html"
)
FILE = "sources/prospectus/lines.txt"
LINE = re.compile(r"^\d+: (.*)$")
LABEL = re.compile(
    r"^(?:(?:mortgage\s+)?loan\s*)?"
    r"(?:#|no\.?|number|id(?:\s+(?:#|no\.?|number))?)$",
    re.IGNORECASE,
)
ANNEX_NEXT = re.compile(r"^(ANNEX|Annex) [B-Z]\b", re.IGNORECASE)
EXPECTED = [(5, 11), (29, 30), (37, 43)]


def flatten_fixture() -> list[str]:
    return prospectus.flatten(FIXTURE.read_bytes())


def passages(text: str) -> list[tuple[int, list[str]]]:
    result: list[tuple[int, list[str]]] = []
    number = None
    for line in text.splitlines():
        heading = re.match(r"^## P(\d+)\b", line)
        if heading is not None:
            number = int(heading.group(1))
            result.append((number, []))
            continue
        match = LINE.match(line)
        if match is not None and number is not None:
            result[-1][1].append(match.group(1))
    return result


def is_header(line: str) -> bool:
    cells = line.split(" | ")
    return (
        " | " in line
        and len(cells) >= 5
        and LABEL.match(cells[0].strip()) is not None
    )


def put_run_dir(root: str, lines: list[str], passage: tuple[int, int]):
    run_dir = Path(root) / "run"
    (run_dir / "sources" / "prospectus").mkdir(parents=True)
    (run_dir / FILE).write_text("\n".join(lines) + "\n", encoding="utf-8")
    start, end = passage
    body = "\n".join(
        "{0}: {1}".format(index, lines[index - 1])
        for index in (start, end)
    )
    (run_dir / "passages.md").write_text(
        "## P1 (file: {0}, lines {1}-{2})\n{3}\n".format(FILE, start, end, body),
        encoding="utf-8",
    )
    return run_dir


def annex_row(lines: list[str], index: int, column: str) -> dict:
    return {
        "id": "L6_appraised_value",
        "kind": "text",
        "file": FILE,
        "lines_ref": index,
        "quote": lines[index - 1],
        "printed": "99,400,000",
        "scale": 1,
        "value": 99400000,
        "column": column,
        "passage_id": "P1",
    }


class AnnexChunkTests(unittest.TestCase):
    def test_one_passage_per_chunk(self):
        lines = flatten_fixture()
        text = prospectus.cut(lines, "6")
        found = passages(text)
        self.assertEqual([number for number, _ in found], [1, 2, 3, 4])
        annex = [body for _, body in found[1:]]
        self.assertEqual(len(annex), 3, "expected one passage per chunk")
        self.assertEqual(
            annex,
            [[lines[header - 1], lines[row - 1]] for header, row in EXPECTED],
        )
        for body in annex:
            self.assertTrue(is_header(body[0]), "chunk header missing")
            self.assertEqual(body[1].split(" | ")[0], "6")
            self.assertEqual(len(body), 2, "no other loan's row in an annex passage")
        self.assertNotIn("not part of Annex A", text)
        self.assertIn("LOAN #6 Summary", found[0][1][0])

    def test_check_column_later_chunk(self):
        lines = flatten_fixture()
        header, row = EXPECTED[2]
        with TemporaryDirectory() as tmp:
            run_dir = put_run_dir(tmp, lines, (header, row))
            kept = cite.check_text(
                annex_row(lines, row, "Appraised Value ($)"), run_dir
            )
            self.assertEqual(kept, (True, ""))
            rejected = cite.check_text(
                annex_row(lines, row, "Originator"), run_dir
            )
            self.assertEqual(rejected, (False, "column not valid"))

    def test_header_label_shared(self):
        self.assertTrue(prospectus.is_header_label("Loan ID Number"))
        self.assertFalse(prospectus.is_header_label("Property Name"))
        lines = flatten_fixture()
        header, row = EXPECTED[2]
        passage = [(header, lines[header - 1]), (row, lines[row - 1])]
        with mock.patch.object(
            cite.prospectus, "is_header_label", wraps=prospectus.is_header_label
        ) as spy:
            verdict = cite._check_passage_column(
                passage, lines[row - 1], "Appraised Value ($)", "99,400,000"
            )
        self.assertEqual(verdict, (True, ""))
        spy.assert_called()


if __name__ == "__main__":
    unittest.main()
