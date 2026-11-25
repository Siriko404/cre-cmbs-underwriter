"""FETCH-01: verify passages.md files each asset under its correct section."""

from __future__ import annotations

import argparse
import json
import re
from pathlib import Path

from tests.evidence import write_evidence


def _sections(passages_md):
    sections = []
    heading = None
    body = []
    for line in passages_md.splitlines():
        if line.lstrip().startswith("#"):
            if heading is not None:
                sections.append((heading, "\n".join(body)))
            heading = line.lstrip().lstrip("#").strip()
            body = []
        else:
            body.append(line)
    if heading is not None:
        sections.append((heading, "\n".join(body)))
    return sections


def compare(passages_md, truth):
    """Return counts of assets found and any sections placed incorrectly."""
    sections = _sections(passages_md)
    assets = truth.get("assets", [])
    expected = truth.get("sections", {})
    found = 0
    wrong = []
    missing = []
    for asset in assets:
        marker = "[" + str(asset) + "_"
        hits = [heading for heading, body in sections if marker in body]
        if not hits:
            missing.append(str(asset))
            continue
        found += 1
        token = str(expected.get(asset, str(asset))).lstrip("#").strip()
        pattern = re.compile(r"\b" + re.escape(token) + r"\b")
        if any(pattern.search(heading) is None for heading in hits):
            wrong.append(str(asset))
    return {
        "assets_found": found,
        "assets_expected": len(assets),
        "wrong_sections": wrong,
        "missing": missing,
        "pass": found == len(assets) and not wrong and not missing,
    }


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("passages", help="path to passages.md")
    parser.add_argument("truth", help="JSON truth with assets/sections")
    args = parser.parse_args(argv)
    passages = Path(args.passages).read_text(encoding="utf-8")
    truth = json.loads(Path(args.truth).read_text(encoding="utf-8"))
    result = compare(passages, truth)
    payload = {
        "case": "fetch01",
        "assets": result["assets_expected"],
        "found": result["assets_found"],
        "wrong": len(result["wrong_sections"]),
        "fields": result["wrong_sections"] + result["missing"],
        "pass": result["pass"],
    }
    write_evidence("fetch01_passages", payload)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
