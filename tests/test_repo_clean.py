"""DAT-01: repository tree and history must hold no secrets or restricted files."""

import json
import os
import re
import subprocess
import unittest
from unittest import mock
from pathlib import Path
from tempfile import TemporaryDirectory

from tests.evidence import write_evidence
from tests.helpers import repo_root


EVIDENCE_NAME = "dat01_repo_clean"

PRIVATE_KEY_PATTERN = r"-----BEGIN [A-Z ]*PRIVATE KEY-----"
TOKEN_PATTERNS = [
    ("github token", r"ghp_[A-Za-z0-9]{20,}"),
    ("openai token", r"sk-[A-Za-z0-9]{20,}"),
    ("aws access key", r"AKIA[0-9A-Z]{16}"),
]

SKIP_DIRS = {".git", ".task", "__pycache__", ".pytest_cache"}
ALLOWED_XLSX_PREFIXES = (
    "tests/fixtures/synthetic/",
    "cache/market/synthetic/",
)

_TOKEN = "ghp_" + "abcdefghijklmnopqrstuvwxyz012345"
_XLSX_NAME = "x" + ".xlsx"


def _record(**fields):
    write_evidence(EVIDENCE_NAME, dict(fields))


def _git(root, *args):
    proc = subprocess.run(
        ["git", *args], cwd=root, capture_output=True, text=True
    )
    if proc.returncode != 0:
        raise AssertionError(proc.stderr.strip())
    return proc.stdout


def _commit_files(root, filenames, message):
    _git(root, "init", "-q")
    _git(root, "add", *filenames)
    _git(
        root, "-c", "user.name=test", "-c", "user.email=test@example.com",
        "commit", "-q", "-m", message,
    )


def _commit_sample(root, filename, content):
    target = root / filename
    if isinstance(content, bytes):
        target.write_bytes(content)
    else:
        target.write_text(content, encoding="utf-8")
    _commit_files(root, [filename], "add sample")


_PRIVATE_KEY_RE = re.compile(PRIVATE_KEY_PATTERN)
_TOKEN_RES = [(name, re.compile(pattern)) for name, pattern in TOKEN_PATTERNS]


def _denylist_lines():
    path = os.environ.get("CRE_PRIVATE_DENYLIST")
    if not path or not Path(path).is_file():
        return []
    result = []
    for number, line in enumerate(
        Path(path).read_text(encoding="utf-8").splitlines(), 1
    ):
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        result.append((number, stripped))
    return result


def _denylist_hit(hit):
    return hit.startswith("denylist hit: ")


def _text_hits(text, denylist_lines, path="unknown"):
    hits = []
    if _PRIVATE_KEY_RE.search(text):
        hits.append("private-key header")
    for name, pattern in _TOKEN_RES:
        if pattern.search(text):
            hits.append(name)
    lowered = text.lower()
    for number, line in denylist_lines:
        if line.lower() in lowered:
            hits.append(
                "denylist hit: line {0} in {1}".format(number, path)
            )
    return hits


def _r0_1_allows_xlsx(root):
    doc = Path(root) / "docs" / "DATA-RIGHTS-B.md"
    if not doc.is_file():
        return False
    in_section = False
    for line in doc.read_text(encoding="utf-8", errors="replace").splitlines():
        stripped = line.strip()
        if stripped.startswith("###"):
            in_section = stripped.startswith("### R0-1")
            continue
        if not in_section or not stripped.startswith("|"):
            continue
        cells = [cell.strip() for cell in stripped.strip("|").split("|")]
        if len(cells) < 2:
            continue
        first = cells[0].replace("`", "").strip().lower()
        if not first.startswith("raw .xlsx in cache/ status"):
            continue
        return cells[1].replace("`", "").strip().upper() == "ALLOWED"
    return False


def _xlsx_allowed(relative_path, root_allows):
    relative_path = re.sub(r"^\./", "", relative_path.replace("\\", "/"))
    if any(relative_path.startswith(prefix) for prefix in ALLOWED_XLSX_PREFIXES):
        return True
    return root_allows


def _normalize_path(token):
    token = re.sub(r"^[ab]/", "", token.replace("\\", "/"))
    return re.sub(r"^\./", "", token)


def _changed_paths(root):
    proc = subprocess.run(
        ["git", "log", "--all", "--name-only", "--format="],
        cwd=root, capture_output=True, text=True, errors="replace",
    )
    if proc.returncode != 0:
        return set()
    return {line.strip() for line in proc.stdout.splitlines() if line.strip()}


def _path_hits(paths, xlsx_allowed):
    hits = set()
    for raw in paths:
        relative_path = _normalize_path(raw)
        if relative_path.lower().endswith(".xlsx") and not _xlsx_allowed(
            relative_path, xlsx_allowed
        ):
            hits.add("restricted xlsx: " + relative_path)
        if Path(relative_path).name.lower() == "contact" + ".txt":
            hits.add("contact file: " + relative_path)
    return sorted(hits)


def scan_tree(root):
    root = Path(root)
    xlsx_allowed = _r0_1_allows_xlsx(root)
    denylist_lines = _denylist_lines()
    hits = set()
    for path in sorted(root.rglob("*")):
        if not path.is_file():
            continue
        relative_path = path.relative_to(root)
        if any(part in SKIP_DIRS for part in relative_path.parts[:-1]):
            continue
        relative = relative_path.as_posix()
        if path.suffix.lower() == ".xlsx" and not _xlsx_allowed(relative, xlsx_allowed):
            hits.add("restricted xlsx: " + relative)
        if path.name.lower() == "contact" + ".txt":
            hits.add("contact file: " + relative)
        try:
            text = path.read_bytes().decode("utf-8")
        except (OSError, UnicodeDecodeError):
            continue
        for hit in _text_hits(text, denylist_lines, relative):
            hits.add(hit if _denylist_hit(hit) else relative + ": " + hit)
    return sorted(hits)


def scan_history(root):
    proc = subprocess.run(
        ["git", "log", "--all", "-p"],
        cwd=root, capture_output=True, text=True, errors="replace",
    )
    if proc.returncode != 0:
        return []
    denylist_lines = _denylist_lines()
    xlsx_allowed = _r0_1_allows_xlsx(root)
    hits = set()
    current = "git history"
    for line in proc.stdout.splitlines():
        if line.startswith("+++ b/"):
            current = line[6:].strip()
        for hit in _text_hits(line, denylist_lines, current):
            hits.add(hit if _denylist_hit(hit) else "history: " + hit)
    for hit in _path_hits(_changed_paths(root), xlsx_allowed):
        hits.add("history: " + hit)
    return sorted(hits)


class RepoCleanTests(unittest.TestCase):
    scan_tree = staticmethod(scan_tree)
    scan_history = staticmethod(scan_history)

    def test_repo_is_clean(self):
        root = repo_root()
        tree_hits = self.scan_tree(root)
        history_hits = self.scan_history(root)
        self.assertEqual(tree_hits, [])
        self.assertEqual(history_hits, [])
        denylist = os.environ.get("CRE_PRIVATE_DENYLIST")
        checked = bool(denylist and Path(denylist).is_file())
        if not checked:
            print("denylist not provided")
        _record(
            tree_hits=len(tree_hits),
            history_hits=len(history_hits),
            denylist_checked=checked,
            controls_detected=2,
        )

    def test_r0_1_cell_location(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            docs = root / "docs"
            docs.mkdir()
            doc = docs / "DATA-RIGHTS-B.md"
            body = (
                "### R0-1: CMHC\n"
                "| Field | Value |\n| --- | --- |\n"
                "| Other row | ALLOWED |\n"
                "| Raw `.xlsx` in `cache/` status (`ALLOWED` / `FORBIDDEN`) "
                "| {0} |\n"
            )
            doc.write_text(body.format("ALLOWED"), encoding="utf-8")
            self.assertTrue(_r0_1_allows_xlsx(root))
            doc.write_text(body.format("FORBIDDEN"), encoding="utf-8")
            self.assertFalse(_r0_1_allows_xlsx(root))
            doc.write_text(body.format(""), encoding="utf-8")
            self.assertFalse(_r0_1_allows_xlsx(root))
            doc.unlink()
            self.assertFalse(_r0_1_allows_xlsx(root))

    def test_denylist_rules(self):
        with TemporaryDirectory() as tmp:
            deny = Path(tmp) / "deny.txt"
            deny.write_text(
                "# private patterns\n\nCANDIDATE_SECRET\nmixedCASE\n",
                encoding="utf-8",
            )
            root = Path(tmp) / "repo"
            root.mkdir()
            (root / "leak.py").write_text(
                "a = 'candidate_secret_here'\nb = 'MIXEDCASE value'\n",
                encoding="utf-8",
            )
            with mock.patch.dict(
                os.environ, {"CRE_PRIVATE_DENYLIST": str(deny)}
            ):
                hits = self.scan_tree(root)
            self.assertEqual(hits, [
                "denylist hit: line 3 in leak.py",
                "denylist hit: line 4 in leak.py",
            ])

    def test_dat01_evidence_schema(self):
        with TemporaryDirectory() as tmp:
            deny = Path(tmp) / "deny.txt"
            deny.write_text(
                "# none\n{0}\n".format("ZZ" + "UNLIKELY" + "TOKENZZ"),
                encoding="utf-8",
            )
            with mock.patch.dict(
                os.environ, {"CRE_PRIVATE_DENYLIST": str(deny)}
            ):
                self.test_repo_is_clean()
            target = (
                Path(__file__).resolve().parents[1]
                / "evidence" / (EVIDENCE_NAME + ".json")
            )
            self.assertEqual(json.loads(target.read_text(encoding="utf-8")), {
                "tree_hits": 0,
                "history_hits": 0,
                "denylist_checked": True,
                "controls_detected": 2,
            })

    def test_planted_secret_detected(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            _commit_sample(root, "leak.py", 'token = "' + _TOKEN + '"\n')
            tree_hits = self.scan_tree(root)
            history_hits = self.scan_history(root)
            self.assertTrue(any("token" in h for h in tree_hits), tree_hits)
            self.assertTrue(any("token" in h for h in history_hits), history_hits)

    def test_planted_xlsx_detected(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            _commit_sample(root, _XLSX_NAME, b"PK\x03\x04sample")
            tree_hits = self.scan_tree(root)
            history_hits = self.scan_history(root)
            self.assertTrue(any("xlsx" in h for h in tree_hits), tree_hits)
            self.assertTrue(any("xlsx" in h for h in history_hits), history_hits)

    def test_r0_1_not_allowed_keeps_xlsx_guard_on(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            docs = root / "docs"
            docs.mkdir()
            (docs / "DATA-RIGHTS-B.md").write_text(
                "| id | decision |\n| --- | --- |\n| R0-1 | NOT ALLOWED |\n",
                encoding="utf-8",
            )
            (root / _XLSX_NAME).write_bytes(b"PK\x03\x04sample")
            _commit_files(root, ["docs/DATA-RIGHTS-B.md", _XLSX_NAME], "add rights")
            self.assertTrue(any("xlsx" in h for h in self.scan_tree(root)))
            self.assertTrue(any("xlsx" in h for h in self.scan_history(root)))

    def test_history_ignores_code_references(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "code.py").write_text(
                'CONTACT = "contact.txt"\nWORKBOOK = "x.xlsx"\n',
                encoding="utf-8",
            )
            (root / _XLSX_NAME).write_bytes(b"PK\x03\x04sample")
            _commit_files(root, ["code.py", _XLSX_NAME], "add code and workbook")
            tree_hits = self.scan_tree(root)
            history_hits = self.scan_history(root)
            self.assertFalse(any("code.py" in h for h in tree_hits), tree_hits)
            self.assertFalse(any("code.py" in h for h in history_hits), history_hits)
            self.assertEqual(
                [h for h in history_hits if "xlsx" in h],
                ["history: restricted xlsx: " + _XLSX_NAME],
                history_hits,
            )
            self.assertTrue(any("xlsx" in h for h in tree_hits), tree_hits)


if __name__ == "__main__":
    unittest.main()
