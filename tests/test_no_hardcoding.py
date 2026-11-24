"""NUM-05: no hardcoded trust or entity identifiers in the repository."""

import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from tests.evidence import write_evidence
from tests.helpers import repo_root


FORBIDDEN = [
    "CGCMT", "1924870", "BBCMS", "1937985", "2550 M Street", "Squire Patton",
]

EVIDENCE_NAME = "num05_no_hardcoding"


def _record(**fields):
    target = Path(__file__).resolve().parents[1] / "evidence" / (EVIDENCE_NAME + ".json")
    payload = json.loads(target.read_text(encoding="utf-8")) if target.is_file() else {}
    payload.update(fields)
    write_evidence(EVIDENCE_NAME, payload)


def scan(roots, exempt):
    skipped = {path.resolve() for path in exempt}
    hits = []
    for root in roots:
        root = Path(root)
        if not root.is_dir():
            continue
        for path in sorted(root.rglob("*")):
            if not path.is_file() or path.resolve() in skipped:
                continue
            try:
                lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
            except OSError:
                continue
            for lineno, line in enumerate(lines, 1):
                lowered = line.lower()
                for term in FORBIDDEN:
                    if term.lower() in lowered:
                        hits.append((str(path), lineno, term))
    return hits


class NoHardcodingTests(unittest.TestCase):
    scan = staticmethod(scan)

    def test_repo_has_zero_hits(self):
        root = repo_root()
        roots = [root / "src", root / "skills", root / "data"]
        exempt = {root / "data" / "trust_aliases.json"}
        hits = self.scan(roots, exempt)
        self.assertEqual(hits, [])
        _record(hits=len(hits))

    def test_planted_hit_detected(self):
        with TemporaryDirectory() as tmp:
            target = Path(tmp) / "planted.py"
            target.write_text('if trust == "CGCMT-2022-GC48":\n', encoding="utf-8")
            hits = self.scan([Path(tmp)], set())
            self.assertEqual(len(hits), 1)
            self.assertEqual(hits[0][2], "CGCMT")
        _record(control_detected=True)


if __name__ == "__main__":
    unittest.main()
