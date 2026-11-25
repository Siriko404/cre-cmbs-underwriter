"""Build deterministic three-month and two-month watch fixtures."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

from tests.fixtures.xml.make_xml import make_xml

CIK = "9999999"
TRUST_NAME = "Invented Watch Trust 2026-W1"
MONTHS = ("202608", "202609", "202610")
PERIOD_ENDS = {
    "202608": "2026-08-31",
    "202609": "2026-09-30",
    "202610": "2026-10-31",
}
ASSETS = ("6", "7")


def _asset_xml(asset: str, month: str, split: bool) -> str:
    occupancy = "0.80" if asset == "6" and month == "202609" else "0.95"
    loan = {
        "reportingPeriodEndDate": PERIOD_ENDS[month],
        "maturityDate": "2030-10-31",
        "originationDate": "2020-10-31",
        "originalLoanAmount": "10000000",
        "reportPeriodEndScheduledLoanBalanceAmount": "8000000",
        "scheduledPrincipalBalanceSecuritizationAmount": "8000000",
        "scheduledPrincipalAmount": "0",
        "totalScheduledPrincipalInterestDueAmount": "50000",
        "reportPeriodInterestRatePercentage": "0.05",
        "interestOnlyIndicator": "true",
        "originalInterestOnlyTermNumber": "120",
        "originalAmortizationTermNumber": "0",
        "modifiedIndicator": "false",
        "reportPeriodModificationIndicator": "false",
        "paymentStatusLoanCode": "0",
        "loanStructureCode": "A1" if split and asset == "6" else "WL",
    }
    prop = {
        "propertyName": "Fixture Property " + asset,
        "propertyCity": "Synthetic City",
        "mostRecentNetOperatingIncomeAmount": "1000000",
        "mostRecentDebtServiceAmount": "600000",
        "mostRecentPhysicalOccupancyPercentage": occupancy,
        "mostRecentDebtServiceCoverageCode": "F",
        "debtServiceCoverageNetOperatingIncomeSecuritizationPercentage": "1.80",
        "physicalOccupancySecuritizationPercentage": "0.95",
        "mostRecentFinancialsStartDate": PERIOD_ENDS[month][:4] + "-01-01",
        "mostRecentFinancialsEndDate": PERIOD_ENDS[month],
        "mostRecentValuationAmount": "15000000",
        "mostRecentValuationDate": "2026-06-30",
        "mostRecentRevenueAmount": "1400000",
        "operatingExpensesAmount": "400000",
    }
    return make_xml(loan=loan, properties=[prop], asset_number=asset).split("\n", 1)[1]


def _document(months, split: bool) -> str:
    parts = ["<document>"]
    for month in months:
        for asset in ASSETS:
            parts.append(_asset_xml(asset, month, split))
    parts.append("</document>")
    return "\n".join(parts) + "\n"


def _rows_payload(split: bool) -> dict:
    if not split:
        return {"mode": "loan", "asset": "6", "rows": []}
    return {
        "mode": "loan",
        "asset": "6",
        "rows": [{
            "id": "L6_whole_cutoff_balance",
            "field": "whole_cutoff_balance",
            "passage_id": "P1",
            "file": "sources/prospectus/lines.txt",
            "lines_ref": 1,
            "quote": "Whole loan balance 20000000.",
            "printed": "20000000",
            "scale": 1,
            "value": 20000000,
            "column": None,
        }],
    }


def make_cache(root: Path, months=MONTHS, split: bool = False,
               cached_rows: bool = True) -> Path:
    root = Path(root)
    trust_dir = root / "trusts" / CIK
    trust_dir.mkdir(parents=True)
    selected = tuple(months)
    filings = []
    checksums = {}
    for index, month in enumerate(selected, start=1):
        accession = "0009999999-26-{0:06d}".format(index)
        relative = "trusts/{0}/{1}.xml".format(CIK, accession)
        target = root / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        data = _document((month,), split).encode("utf-8")
        target.write_bytes(data)
        checksums[relative] = hashlib.sha256(data).hexdigest()
        filings.append({
            "accession": accession,
            "filing_date": PERIOD_ENDS[month].replace("-", "")[:4] + "-" +
            PERIOD_ENDS[month][5:7] + "-13",
            "file": relative,
        })
    filings.reverse()
    rows_map = {}
    if cached_rows:
        relative = "trusts/{0}/rows_L6.json".format(CIK)
        target = root / relative
        data = (json.dumps(_rows_payload(split), indent=2) + "\n").encode("utf-8")
        target.write_bytes(data)
        checksums[relative] = hashlib.sha256(data).hexdigest()
        rows_map["6"] = relative
    index = {
        "cache_date": "2026-11-01",
        "trusts": {
            CIK: {
                "name": TRUST_NAME,
                "filings": filings,
                "prospectus": None,
                "prospectus_filing_date": None,
                "rows": rows_map,
            }
        },
        "sha256": checksums,
    }
    (root / "index.json").write_text(
        json.dumps(index, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )
    return root
