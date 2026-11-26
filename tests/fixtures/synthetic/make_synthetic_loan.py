"""Reusable synthetic ABS-EE loan cache builder for unit and CLI tests.

Uses only made-up trust names, CIKs (8880001+) and asset numbers.
"""

from __future__ import annotations

import csv
import hashlib
import json
import os
import subprocess
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[3]
MINI_PROSP = REPO / "tests" / "fixtures" / "cache_mini" / "trusts" / "9999999" / "mini_424b2.html"


def make_xml_str(asset_number: str, end_date: str, loan_fields: dict, properties: list[dict]) -> str:
    lines = ['<?xml version="1.0" encoding="utf-8"?>', "<assets>"]
    lines.append(f"<assetNumber>{asset_number}</assetNumber>")
    lines.append(f"<reportingPeriodEndDate>{end_date}</reportingPeriodEndDate>")
    for k, v in loan_fields.items():
        if v is not None:
            lines.append(f"<{k}>{v}</{k}>")
    for p in properties:
        lines.append("<property>")
        for k, v in p.items():
            if v is not None:
                lines.append(f"<{k}>{v}</{k}>")
        lines.append("</property>")
    lines.append("</assets>")
    return "\n".join(lines) + "\n"


def make_multi_asset_xml_str(end_date: str, assets: list[tuple[str, dict, list[dict]]]) -> str:
    lines = ['<?xml version="1.0" encoding="utf-8"?>', "<assetData>"]
    for asset_number, loan_fields, properties in assets:
        lines.append("<assets>")
        lines.append(f"<assetNumber>{asset_number}</assetNumber>")
        lines.append(f"<reportingPeriodEndDate>{end_date}</reportingPeriodEndDate>")
        for k, v in loan_fields.items():
            if v is not None:
                lines.append(f"<{k}>{v}</{k}>")
        for p in properties:
            lines.append("<property>")
            for k, v in p.items():
                if v is not None:
                    lines.append(f"<{k}>{v}</{k}>")
            lines.append("</property>")
        lines.append("</assets>")
    lines.append("</assetData>")
    return "\n".join(lines) + "\n"


def base_loan_fields(**overrides) -> dict:
    fields = {
        "loanStructureCode": "WL",
        "originationDate": "2021-01-15",
        "maturityDate": "2031-01-15",
        "originalLoanAmount": "10000000",
        "originalTermLoanNumber": "120",
        "originalAmortizationTermNumber": "0",
        "originalInterestOnlyTermNumber": "120",
        "interestOnlyIndicator": "true",
        "originalInterestRatePercentage": "0.05",
        "reportPeriodInterestRatePercentage": "0.05",
        "originalInterestRateTypeCode": "1",
        "paymentTypeCode": "3",
        "periodicPrincipalAndInterestPaymentSecuritizationAmount": "41666.67",
        "scheduledPrincipalAmount": "0",
        "totalScheduledPrincipalInterestDueAmount": "41666.67",
        "paymentStatusLoanCode": "0",
        "modifiedIndicator": "false",
        "reportPeriodModificationIndicator": "false",
        "reportPeriodEndScheduledLoanBalanceAmount": "10000000",
        "scheduledPrincipalBalanceSecuritizationAmount": "10000000",
    }
    fields.update(overrides)
    return fields


def base_prop_fields(idx: int = 1, **overrides) -> dict:
    fields = {
        "propertyName": f"Synthetic Property {idx}",
        "propertyCity": "Synthetic City",
        "propertyState": "ON",
        "propertyTypeCode": "OF",
        "mostRecentDebtServiceCoverageCode": "F",
        "mostRecentNetOperatingIncomeAmount": "900000",
        "mostRecentDebtServiceAmount": "500000",
        "mostRecentPhysicalOccupancyPercentage": "0.95",
        "physicalOccupancySecuritizationPercentage": "0.95",
        "mostRecentFinancialsStartDate": "2025-07-01",
        "mostRecentFinancialsEndDate": "2026-06-30",
        "mostRecentValuationAmount": "15000000",
        "mostRecentValuationDate": "2026-06-30",
        "valuationSecuritizationAmount": "15000000",
        "valuationSecuritizationDate": "2025-06-30",
        "netOperatingIncomeSecuritizationAmount": "850000",
        "mostRecentRevenueAmount": "1400000",
        "operatingExpensesAmount": "500000",
        "DefeasedStatusCode": "N",
        "propertyStatusCode": "6",
    }
    fields.update(overrides)
    return fields


def build_cache(
    root: Path,
    cik: str,
    trust_name: str,
    assets: list[tuple[str, dict, list[dict]]],
    acc_prefix: str = "0008880001",
) -> Path:
    cdir = root / "cache"
    tdir = cdir / "trusts" / cik
    tdir.mkdir(parents=True, exist_ok=True)
    dates = [
        (f"{acc_prefix}-26-000003", "2026-10-13", "2026-10-31"),
        (f"{acc_prefix}-26-000002", "2026-09-13", "2026-09-30"),
        (f"{acc_prefix}-26-000001", "2026-08-13", "2026-08-31"),
    ]
    filings = []
    hashes = {}
    for acc, fdate, rdate in dates:
        rel = f"trusts/{cik}/{acc}.xml"
        if len(assets) == 1:
            a_num, lf, props = assets[0]
            xml_bytes = make_xml_str(a_num, rdate, lf, props).encode("utf-8")
        else:
            xml_bytes = make_multi_asset_xml_str(rdate, assets).encode("utf-8")
        (cdir / rel).write_bytes(xml_bytes)
        hashes[rel] = hashlib.sha256(xml_bytes).hexdigest()
        filings.append({"accession": acc, "filing_date": fdate, "file": rel})
    prosp_rel = f"trusts/{cik}/prospectus.html"
    prosp_bytes = MINI_PROSP.read_bytes()
    (cdir / prosp_rel).write_bytes(prosp_bytes)
    hashes[prosp_rel] = hashlib.sha256(prosp_bytes).hexdigest()
    index = {
        "cache_date": "2026-11-01",
        "trusts": {
            cik: {
                "name": trust_name,
                "filings": filings,
                "prospectus": prosp_rel,
                "prospectus_filing_date": "2026-10-20",
                "rows": {},
            }
        },
        "properties": {},
        "markets": {},
        "sha256": hashes,
    }
    (cdir / "index.json").write_text(json.dumps(index, indent=2), encoding="utf-8")
    return cdir


def run_loan_cli(root: Path, cdir: Path, cik: str, asset_number: str):
    wdir = root / "workdir"
    wdir.mkdir(parents=True, exist_ok=True)
    env = dict(os.environ)
    env["CRE_CREDIT_CACHE"] = str(cdir)
    env["CRE_CREDIT_WORKDIR"] = str(wdir)
    p_fetch = subprocess.run(
        [sys.executable, "tools/fetch.py", "loan", cik, asset_number, "--offline"],
        cwd=REPO, env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
    )
    if p_fetch.returncode != 0:
        return p_fetch, None, None, wdir
    (wdir / "run" / "rows.json").write_text(json.dumps({"rows": []}), encoding="utf-8")
    p_check = subprocess.run(
        [sys.executable, "tools/check.py"],
        cwd=REPO, env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
    )
    p_finish = subprocess.run(
        [sys.executable, "tools/finish.py"],
        cwd=REPO, env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
    )
    return p_fetch, p_check, p_finish, wdir


def run_watch_cli(root: Path, cdir: Path, cik: str, loans_arg: str):
    wdir = root / "workdir_watch"
    wdir.mkdir(parents=True, exist_ok=True)
    env = dict(os.environ)
    env["CRE_CREDIT_CACHE"] = str(cdir)
    env["CRE_CREDIT_WORKDIR"] = str(wdir)
    p_fetch = subprocess.run(
        [sys.executable, "tools/fetch.py", "watch", cik, "--loans", loans_arg, "--offline"],
        cwd=REPO, env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
    )
    if p_fetch.returncode != 0:
        return p_fetch, None, None, wdir
    p_check = subprocess.run(
        [sys.executable, "tools/check.py"],
        cwd=REPO, env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
    )
    p_finish = subprocess.run(
        [sys.executable, "tools/finish.py"],
        cwd=REPO, env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
    )
    return p_fetch, p_check, p_finish, wdir


def read_calcs(wdir: Path) -> dict[str, dict]:
    with (wdir / "run" / "calcs.csv").open(newline="", encoding="utf-8") as fh:
        return {r["id"]: r for r in csv.DictReader(fh)}


def read_data(wdir: Path) -> list[dict]:
    with (wdir / "run" / "data.csv").open(newline="", encoding="utf-8") as fh:
        return list(csv.DictReader(fh))
