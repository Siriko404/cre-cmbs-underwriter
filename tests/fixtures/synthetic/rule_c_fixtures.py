"""Synthetic fixtures for Rule Set C (B-BAR C1-C12, JUDGE-RULES).

Uses only made-up trust names, CIKs (8880580-8880650), and synthetic asset numbers.
"""

from __future__ import annotations

import csv
import hashlib
import json
import os
import subprocess
import sys
from pathlib import Path

from tests.fixtures.synthetic.make_synthetic_loan import (
    REPO,
    base_loan_fields,
    base_prop_fields,
    build_cache,
    run_loan_cli,
)
from tests.fixtures.xml.make_xml import make_xml

MINI_HTML = REPO / "tests" / "fixtures" / "cache_mini" / "trusts" / "9999999" / "mini_424b2.html"


def read_calcs(wdir: Path) -> dict[str, dict]:
    with (wdir / "run" / "calcs.csv").open(newline="", encoding="utf-8") as fh:
        return {row["id"]: row for row in csv.DictReader(fh)}


def read_handoff(wdir: Path) -> str:
    return (wdir / "run" / "handoff.md").read_text(encoding="utf-8")


def build_multi_month_cache(
    root: Path,
    cik: str,
    trust_name: str,
    filings_spec: list[tuple[str, str, str, list[tuple[str, dict, list[dict]]]]],
    prospectus_html: bytes | None = None,
    cached_rows: dict[str, dict] | None = None,
) -> Path:
    """Build an offline cache with arbitrary monthly filings (newest first).

    filings_spec: list of (accession, filing_date, period_end, assets_list)
    """
    cdir = root / f"cache_{cik}"
    tdir = cdir / "trusts" / cik
    tdir.mkdir(parents=True, exist_ok=True)
    sha = {}
    filings = []
    for acc, fdate, pend, assets_list in filings_spec:
        blocks = []
        for aid, lf, pfs in assets_list:
            lf_copy = dict(lf)
            if pend is not None:
                lf_copy["reportingPeriodEndDate"] = pend
            raw = make_xml(lf_copy, pfs, asset_number=aid)
            start = raw.find("<assets")
            end = raw.rfind("</assets>")
            blocks.append(raw[start:end + len("</assets>")] if start != -1 and end != -1 else raw)
        xml_bytes = (
            '<?xml version="1.0" encoding="UTF-8"?>\n<assetData>\n'
            + "\n".join(blocks)
            + "\n</assetData>\n"
        ).encode("utf-8")
        rel = f"trusts/{cik}/{acc}.xml"
        (cdir / rel).write_bytes(xml_bytes)
        sha[rel] = hashlib.sha256(xml_bytes).hexdigest()
        filings.append({"accession": acc, "filing_date": fdate, "file": rel})

    ps_bytes = prospectus_html if prospectus_html is not None else MINI_HTML.read_bytes()
    ps_rel = f"trusts/{cik}/prospectus.html"
    (cdir / ps_rel).write_bytes(ps_bytes)
    sha[ps_rel] = hashlib.sha256(ps_bytes).hexdigest()

    rows_map = {}
    for aid, payload in (cached_rows or {}).items():
        r_rel = f"trusts/{cik}/rows_L{aid}.json"
        r_bytes = json.dumps(payload).encode("utf-8")
        (cdir / r_rel).write_bytes(r_bytes)
        sha[r_rel] = hashlib.sha256(r_bytes).hexdigest()
        rows_map[aid] = r_rel

    index = {
        "cache_date": "2026-11-26",
        "trusts": {
            cik: {
                "name": trust_name,
                "filings": filings,
                "prospectus": ps_rel,
                "prospectus_filing_date": "2022-06-01",
                "rows": rows_map,
            }
        },
        "markets": {},
        "properties": {},
        "sha256": sha,
    }
    (cdir / "index.json").write_text(json.dumps(index), encoding="utf-8")
    return cdir


def run_loan_with_rows(
    root: Path,
    cdir: Path,
    cik: str,
    asset: str,
    rows_payload: dict | None = None,
) -> tuple[subprocess.CompletedProcess, subprocess.CompletedProcess, subprocess.CompletedProcess, Path]:
    """Run fetch, write optional rows.json, run check and finish."""
    wdir = root / f"work_{cik}_{asset}"
    env = dict(os.environ)
    env["CRE_CREDIT_WORKDIR"] = str(wdir)
    env["CRE_CREDIT_CACHE"] = str(cdir)
    env["PYTHONPATH"] = str(REPO / "src")

    def _run(*args):
        return subprocess.run(
            [sys.executable, *args],
            cwd=REPO,
            env=env,
            capture_output=True,
            text=True,
        )

    pf = _run("tools/fetch.py", "loan", cik, asset, "--offline")
    if pf.returncode != 0:
        return pf, pf, pf, wdir
    if rows_payload is not None:
        (wdir / "run" / "rows.json").write_text(json.dumps(rows_payload), encoding="utf-8")
    elif not (wdir / "run" / "rows.json").is_file():
        (wdir / "run" / "rows.json").write_text(
            json.dumps({"mode": "loan", "asset": asset, "rows": []}), encoding="utf-8"
        )
    pc = _run("tools/check.py")
    if pc.returncode != 0:
        return pf, pc, pc, wdir
    pfin = _run("tools/finish.py")
    return pf, pc, pfin, wdir
