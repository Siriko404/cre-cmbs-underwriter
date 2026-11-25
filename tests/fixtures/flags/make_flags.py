"""Ten planted ABS-EE XML cases for FLG-01 and VRD-01."""

from __future__ import annotations

import json
from pathlib import Path
from tempfile import TemporaryDirectory

from crecredit import loans, paths
from tests.fixtures.xml.make_xml import make_xml

CASES = (
    "f1_dscr_below",
    "f2_dscr_drop",
    "f3_occupancy_drop",
    "f4_maturity_near",
    "f5_payment_late",
    "f6_special_servicing",
    "f7_modification_code",
    "liquidated",
    "defeased",
    "returned_special_servicing",
)

BASE_LOAN = {
    "reportingPeriodEndDate": "2026-10-31",
    "maturityDate": "2030-10-31",
    "originationDate": "2020-10-31",
    "originalLoanAmount": "10000000",
    "reportPeriodEndScheduledLoanBalanceAmount": "10000000",
    "scheduledPrincipalBalanceSecuritizationAmount": "10000000",
    "scheduledPrincipalAmount": "0",
    "totalScheduledPrincipalInterestDueAmount": "500000",
    "interestOnlyIndicator": "true",
    "originalInterestOnlyTermNumber": "120",
    "originalAmortizationTermNumber": "0",
    "modifiedIndicator": "false",
    "reportPeriodModificationIndicator": "false",
    "paymentStatusLoanCode": "0",
}

BASE_PROPERTY = {
    "propertyName": "Planted Office",
    "propertyCity": "Ottawa",
    "mostRecentNetOperatingIncomeAmount": "1200000",
    "mostRecentDebtServiceAmount": "1000000",
    "mostRecentPhysicalOccupancyPercentage": "0.95",
    "mostRecentDebtServiceCoverageCode": "F",
    "debtServiceCoverageNetOperatingIncomeSecuritizationPercentage": "1.40",
    "physicalOccupancySecuritizationPercentage": "0.95",
    "mostRecentFinancialsStartDate": "2026-01-01",
    "mostRecentFinancialsEndDate": "2026-12-31",
    "mostRecentValuationAmount": "15000000",
    "mostRecentValuationDate": "2026-09-30",
}

OVERRIDES = {
    "f1_dscr_below": {
        "mostRecentNetOperatingIncomeAmount": "950000",
        "debtServiceCoverageNetOperatingIncomeSecuritizationPercentage": "1.00",
    },
    "f2_dscr_drop": {
        "mostRecentNetOperatingIncomeAmount": "1000000",
    },
    "f3_occupancy_drop": {
        "mostRecentPhysicalOccupancyPercentage": "0.80",
    },
    "f4_maturity_near": {
        "maturityDate": "2027-09-30",
    },
    "f5_payment_late": {
        "paymentStatusLoanCode": "1",
    },
    "f6_special_servicing": {
        "mostRecentSpecialServicerTransferDate": "2026-09-01",
    },
    "f7_modification_code": {
        "modificationCode": "MOD-1",
    },
    "liquidated": {
        "reportPeriodEndScheduledLoanBalanceAmount": "0",
    },
    "defeased": {
        "DefeasedStatusCode": "F",
    },
    "returned_special_servicing": {
        "mostRecentSpecialServicerTransferDate": "2026-01-01",
        "mostRecentMasterServicerReturnDate": "2026-09-01",
    },
}


def fields_for(case):
    loan = dict(BASE_LOAN)
    prop = dict(BASE_PROPERTY)
    payload = json.loads(
        (paths.data_dir() / "loan_fields.json").read_text(encoding="utf-8")
    )
    property_elements = set(payload["property"])
    for name, value in OVERRIDES.get(case, {}).items():
        if name in prop or name in property_elements:
            prop[name] = value
        else:
            loan[name] = value
    return loan, prop


def make_flags_xml(case, asset_number="6"):
    loan, prop = fields_for(case)
    return make_xml(loan=loan, properties=[prop], asset_number=asset_number)


def rows_for_case(case, prefix="L6", month="202610", asset_number="6"):
    """Parse a planted case and return XML, aggregate and status rows."""
    with TemporaryDirectory() as tmp:
        file = "ex-102.xml"
        (Path(tmp) / file).write_text(
            make_flags_xml(case, asset_number), encoding="utf-8"
        )
        assets = loans.parse(Path(tmp) / file)
        xml_rows = loans.rows_for(tmp, file, asset_number, assets[asset_number], month)
    for row in xml_rows:
        row["locator"] = "asset={0}/{1}/{2}@{3}".format(
            asset_number, row["level"], row["element"], month
        )
    codes = json.loads(
        (paths.data_dir() / "abs_codes.json").read_text(encoding="utf-8")
    )
    result = list(xml_rows)
    result.extend(loans.aggregate(prefix, xml_rows, codes))
    result.extend(loans.status(prefix, xml_rows, codes))
    return result
