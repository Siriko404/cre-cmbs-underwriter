"""Core measures (s.5.2)."""

import unittest
from decimal import Decimal as D, getcontext

from crecredit import cre_measures, policy, rows

getcontext().prec = 28

PREFIX = "L6"
POLICY = policy.load()


def _note(rid, text="", **fields):
    row = rows.note(rid, text, [])
    row.update(fields)
    return row


class MeasuresTests(unittest.TestCase):
    def row(self, result, rid):
        for row in result:
            if row["id"] == rid:
                return row
        self.fail("missing row " + rid)

    def figure(self, result, rid):
        row = self.row(result, rid)
        self.assertEqual(row["kind"], "derived", rid)
        return row["value"]

    def test_core_ratios(self):
        split = _note(PREFIX + "_split", "whole loan", split=False)
        r = [
            rows.derived(PREFIX + "_noi", D("1000000"), [], PREFIX + "_noi"),
            rows.derived(PREFIX + "_reportPeriodEndScheduledLoanBalanceAmount", D("10000000"), [], PREFIX + "_reportPeriodEndScheduledLoanBalanceAmount"),
            rows.derived(PREFIX + "_valuation", D("20000000"), [], PREFIX + "_valuation"),
            rows.note(PREFIX + "_annualization", "annual", []),
            split,
        ]
        result = cre_measures.measures(PREFIX, r, POLICY, "loan")
        self.assertEqual(self.figure(result, PREFIX + "_ltv"), D("0.5"))
        self.assertEqual(self.figure(result, PREFIX + "_debt_yield"), D("0.1"))
        self.assertEqual(self.figure(result, PREFIX + "_cap_rate"), D("0.05"))
        ltv = self.row(result, PREFIX + "_ltv")
        self.assertEqual(ltv["formula"], PREFIX + "_balance / " + PREFIX + "_valuation")
        bal = self.row(result, PREFIX + "_balance")
        self.assertEqual(bal["formula"], PREFIX + "_reportPeriodEndScheduledLoanBalanceAmount")

    def test_breakeven(self):
        split = _note(PREFIX + "_split", "whole loan", split=False)
        opex = rows.derived(PREFIX + "_P0_operatingExpensesAmount", D("500000"), [], PREFIX + "_P0_operatingExpensesAmount")
        rev = rows.derived(PREFIX + "_P0_mostRecentRevenueAmount", D("1500000"), [], PREFIX + "_P0_mostRecentRevenueAmount")
        occ = rows.derived(PREFIX + "_occupancy", D("0.95"), [], PREFIX + "_occupancy")
        noi = rows.derived(PREFIX + "_noi", D("1000000"), [PREFIX + "_P0_mostRecentNetOperatingIncomeAmount"], PREFIX + "_P0_mostRecentNetOperatingIncomeAmount")
        ds = rows.derived(PREFIX + "_ds", D("700000"), [], PREFIX + "_ds")
        r = [opex, rev, occ, noi, ds,
             rows.derived(PREFIX + "_reportPeriodEndScheduledLoanBalanceAmount", D("10000000"), [], PREFIX + "_reportPeriodEndScheduledLoanBalanceAmount"),
             rows.derived(PREFIX + "_valuation", D("20000000"), [], PREFIX + "_valuation"),
             rows.note(PREFIX + "_annualization", "annual", []),
             split]
        result = cre_measures.measures(PREFIX, r, POLICY, "loan")
        be = self.figure(result, PREFIX + "_breakeven_occupancy")
        self.assertEqual(be, (D("500000") + D("700000")) / (D("1500000") / D("0.95")))
        be_row = self.row(result, PREFIX + "_breakeven_occupancy")
        self.assertEqual(be_row["formula"],
                         "(L6_P0_operatingExpensesAmount + L6_ds) / (L6_P0_mostRecentRevenueAmount / L6_occupancy)")

    def test_unannualized_blocks(self):
        split = _note(PREFIX + "_split", "whole loan", split=False)
        r = [
            rows.derived(PREFIX + "_noi", D("1000000"), [], PREFIX + "_noi"),
            rows.derived(PREFIX + "_reportPeriodEndScheduledLoanBalanceAmount", D("10000000"), [], PREFIX + "_reportPeriodEndScheduledLoanBalanceAmount"),
            rows.derived(PREFIX + "_valuation", D("20000000"), [], PREFIX + "_valuation"),
            rows.note(PREFIX + "_annualization", "period (6 months; ...)", []),
            split,
        ]
        result = cre_measures.measures(PREFIX, r, POLICY, "loan")
        for rid in (PREFIX + "_debt_yield", PREFIX + "_breakeven_occupancy",
                    PREFIX + "_noi_vs_uw", PREFIX + "_cap_rate"):
            row = self.row(result, rid)
            self.assertEqual(row["kind"], "note")
            self.assertEqual(row["text"], "not computed (statement period under 6 months)")
        # unclear
        r2 = [rows.derived(PREFIX + "_noi", D("1000000"), [], PREFIX + "_noi"),
              rows.derived(PREFIX + "_reportPeriodEndScheduledLoanBalanceAmount", D("10000000"), [], PREFIX + "_reportPeriodEndScheduledLoanBalanceAmount"),
              rows.derived(PREFIX + "_valuation", D("20000000"), [], PREFIX + "_valuation"),
              rows.note(PREFIX + "_annualization", "unclear (x)", []),
              split]
        result2 = cre_measures.measures(PREFIX, r2, POLICY, "loan")
        for rid in (PREFIX + "_debt_yield", PREFIX + "_breakeven_occupancy",
                    PREFIX + "_noi_vs_uw", PREFIX + "_cap_rate"):
            row = self.row(result2, rid)
            self.assertEqual(row["text"], "not computed (annualization unclear)")

    def test_split_balance_never_trust_note(self):
        split = _note(PREFIX + "_split", "split loan", split=True)
        usable = _note(PREFIX + "_whole_balance_usable", "not computed", usable=False)
        r = [rows.derived(PREFIX + "_noi", D("1000000"), [], PREFIX + "_noi"),
             rows.derived(PREFIX + "_reportPeriodEndScheduledLoanBalanceAmount", D("50000000"), [], PREFIX + "_reportPeriodEndScheduledLoanBalanceAmount"),
             rows.derived(PREFIX + "_valuation", D("20000000"), [], PREFIX + "_valuation"),
             rows.note(PREFIX + "_annualization", "annual", []),
             split, usable]
        result = cre_measures.measures(PREFIX, r, POLICY, "loan")
        bal = self.row(result, PREFIX + "_balance")
        self.assertEqual(bal["kind"], "note")
        # usable true -> prospectus whole cutoff
        split2 = _note(PREFIX + "_split", "split loan", split=True)
        usable2 = _note(PREFIX + "_whole_balance_usable", "usable", usable=True)
        wc = rows.derived(PREFIX + "_whole_cutoff_balance", D("75000000"), [], PREFIX + "_whole_cutoff_balance")
        r2 = [rows.derived(PREFIX + "_noi", D("1000000"), [], PREFIX + "_noi"),
              rows.derived(PREFIX + "_reportPeriodEndScheduledLoanBalanceAmount", D("50000000"), [], PREFIX + "_reportPeriodEndScheduledLoanBalanceAmount"),
              rows.derived(PREFIX + "_valuation", D("20000000"), [], PREFIX + "_valuation"),
              rows.note(PREFIX + "_annualization", "annual", []),
              split2, usable2, wc]
        result2 = cre_measures.measures(PREFIX, r2, POLICY, "loan")
        bal2 = self.row(result2, PREFIX + "_balance")
        self.assertEqual(bal2["kind"], "derived")
        self.assertEqual(bal2["value"], D("75000000"))
        self.assertEqual(bal2["formula"], PREFIX + "_whole_cutoff_balance")

    def test_ltv_date_fallback_logged(self):
        split = _note(PREFIX + "_split", "whole loan", split=False)
        sd = rows.derived(PREFIX + "_P0_valuationSecuritizationDate", D("0"), [], PREFIX + "_P0_valuationSecuritizationDate")
        sd["raw_text"] = "02-24-2022"
        sd["value"] = None
        noi = rows.derived(PREFIX + "_noi", D("1000000"), [PREFIX + "_P0_x"], PREFIX + "_P0_x")
        r = [noi, rows.derived(PREFIX + "_reportPeriodEndScheduledLoanBalanceAmount", D("10000000"), [], PREFIX + "_reportPeriodEndScheduledLoanBalanceAmount"),
             rows.derived(PREFIX + "_valuation", D("20000000"), [], PREFIX + "_valuation"),
             rows.note(PREFIX + "_annualization", "annual", []),
             split, sd]
        result = cre_measures.measures(PREFIX, r, POLICY, "loan")
        ltv_date = self.row(result, PREFIX + "_ltv_date")
        self.assertEqual(ltv_date["text"], "2022-02-24")
        fallbacks = [x for x in result if x["id"] == PREFIX + "_fallback_ltv_date"]
        self.assertEqual(len(fallbacks), 1)
        self.assertEqual(fallbacks[0]["policy_line"], "fallback")

    def test_mixed_valuation_dates(self):
        split = _note(PREFIX + "_split", "whole loan", split=False)
        d0 = rows.derived(PREFIX + "_P0_mostRecentValuationDate", D("0"), [], PREFIX + "_P0_mostRecentValuationDate")
        d0["raw_text"] = "01-01-2022"
        d0["value"] = None
        d1 = rows.derived(PREFIX + "_P1_mostRecentValuationDate", D("0"), [], PREFIX + "_P1_mostRecentValuationDate")
        d1["raw_text"] = "02-02-2022"
        d1["value"] = None
        noi = rows.derived(PREFIX + "_noi", D("1000000"), [PREFIX + "_P0_x", PREFIX + "_P1_x"], PREFIX + "_P0_x")
        r = [noi, rows.derived(PREFIX + "_reportPeriodEndScheduledLoanBalanceAmount", D("10000000"), [], PREFIX + "_reportPeriodEndScheduledLoanBalanceAmount"),
             rows.derived(PREFIX + "_valuation", D("20000000"), [], PREFIX + "_valuation"),
             rows.note(PREFIX + "_annualization", "annual", []),
             split, d0, d1]
        result = cre_measures.measures(PREFIX, r, POLICY, "loan")
        ltv_date = self.row(result, PREFIX + "_ltv_date")
        self.assertEqual(ltv_date["text"], "mixed valuation dates: 2022-01-01, 2022-02-02")
        self.assertEqual(len(ltv_date["refs"]), 2)

    def test_dscr_uw_fallback_chain(self):
        split = _note(PREFIX + "_split", "whole loan", split=False)
        # single property pct present
        pct = rows.derived(PREFIX + "_P0_debtServiceCoverageNetOperatingIncomeSecuritizationPercentage", D("1.68"), [], PREFIX + "_P0_debtServiceCoverageNetOperatingIncomeSecuritizationPercentage")
        noi = rows.derived(PREFIX + "_noi", D("1000000"), [PREFIX + "_P0_x"], PREFIX + "_P0_x")
        r = [pct, noi,
             rows.derived(PREFIX + "_reportPeriodEndScheduledLoanBalanceAmount", D("10000000"), [], PREFIX + "_reportPeriodEndScheduledLoanBalanceAmount"),
             rows.derived(PREFIX + "_valuation", D("20000000"), [], PREFIX + "_valuation"),
             rows.note(PREFIX + "_annualization", "annual", []),
             split]
        result = cre_measures.measures(PREFIX, r, POLICY, "loan")
        dscr = self.row(result, PREFIX + "_dscr_uw")
        self.assertEqual(dscr["kind"], "derived")
        self.assertEqual(dscr["value"], D("1.68"))
        self.assertEqual(dscr["formula"], PREFIX + "_P0_debtServiceCoverageNetOperatingIncomeSecuritizationPercentage")

        # else XML formula
        noi2 = rows.derived(PREFIX + "_noi", D("1000000"), [PREFIX + "_P0_x"], PREFIX + "_P0_x")
        r2 = [noi2,
              rows.derived(PREFIX + "_noi_uw", D("2000000"), [], PREFIX + "_noi_uw"),
              rows.derived(PREFIX + "_periodicPrincipalAndInterestPaymentSecuritizationAmount", D("10000"), [], PREFIX + "_periodicPrincipalAndInterestPaymentSecuritizationAmount"),
              rows.derived(PREFIX + "_reportPeriodEndScheduledLoanBalanceAmount", D("10000000"), [], PREFIX + "_reportPeriodEndScheduledLoanBalanceAmount"),
              rows.derived(PREFIX + "_valuation", D("20000000"), [], PREFIX + "_valuation"),
              rows.note(PREFIX + "_annualization", "annual", []),
              split]
        result2 = cre_measures.measures(PREFIX, r2, POLICY, "loan")
        dscr2 = self.row(result2, PREFIX + "_dscr_uw")
        self.assertEqual(dscr2["kind"], "derived")
        self.assertIn("L6_noi_uw / (12 *", dscr2["formula"])

        # else ps with fallback note
        noi3 = rows.derived(PREFIX + "_noi", D("1000000"), [PREFIX + "_P0_x"], PREFIX + "_P0_x")
        ps = rows.derived(PREFIX + "_dscr_uw_ps", D("1.5"), [], PREFIX + "_dscr_uw_ps")
        r3 = [noi3, ps,
              rows.derived(PREFIX + "_reportPeriodEndScheduledLoanBalanceAmount", D("10000000"), [], PREFIX + "_reportPeriodEndScheduledLoanBalanceAmount"),
              rows.derived(PREFIX + "_valuation", D("20000000"), [], PREFIX + "_valuation"),
              rows.note(PREFIX + "_annualization", "annual", []),
              split]
        result3 = cre_measures.measures(PREFIX, r3, POLICY, "loan")
        dscr3 = self.row(result3, PREFIX + "_dscr_uw")
        self.assertEqual(dscr3["value"], D("1.5"))
        fallbacks = [x for x in result3 if x["id"] == PREFIX + "_fallback_dscr_uw"]
        self.assertEqual(len(fallbacks), 1)
        self.assertEqual(fallbacks[0]["policy_line"], "fallback")

        # else note
        noi4 = rows.derived(PREFIX + "_noi", D("1000000"), [PREFIX + "_P0_x"], PREFIX + "_P0_x")
        r4 = [noi4,
              rows.derived(PREFIX + "_reportPeriodEndScheduledLoanBalanceAmount", D("10000000"), [], PREFIX + "_reportPeriodEndScheduledLoanBalanceAmount"),
              rows.derived(PREFIX + "_valuation", D("20000000"), [], PREFIX + "_valuation"),
              rows.note(PREFIX + "_annualization", "annual", []),
              split]
        result4 = cre_measures.measures(PREFIX, r4, POLICY, "loan")
        dscr4 = self.row(result4, PREFIX + "_dscr_uw")
        self.assertEqual(dscr4["kind"], "note")

    def test_property_mode_uses_value_date(self):
        from crecredit import property_mode
        answers = {
            "city": "Ottawa", "country": "Canada", "property_type": "office",
            "currency": "CAD", "value_date": "2024-05-01", "value": 1000000,
            "loan_amount": 500000, "rate": 0.05, "interest_only": True,
            "annual_gross_rent": 100000, "annual_other_income": 0,
            "annual_operating_expenses": 40000, "occupancy": 0.9,
            "amortization_years": None, "maturity_date": None,
            "size": None, "size_unit": None, "property_name": None,
        }
        base = property_mode.base_rows(answers)
        drows = property_mode.data_rows(answers, "2024-01-01")
        result = cre_measures.measures("prop", base + drows, POLICY, "property")
        ltv_date = self.row(result, "prop_ltv_date")
        self.assertEqual(ltv_date["text"], "2024-05-01")

    def test_mixed_ltv_date_fallback_logged(self):
        split = _note(PREFIX + "_split", "whole loan", split=False)
        d0 = rows.derived(PREFIX + "_P0_valuationSecuritizationDate", D("0"), [], PREFIX + "_P0_valuationSecuritizationDate")
        d0["raw_text"] = "01-01-2022"
        d0["value"] = None
        d1 = rows.derived(PREFIX + "_P1_valuationSecuritizationDate", D("0"), [], PREFIX + "_P1_valuationSecuritizationDate")
        d1["raw_text"] = "02-02-2022"
        d1["value"] = None
        noi = rows.derived(PREFIX + "_noi", D("1000000"), [PREFIX + "_P0_x", PREFIX + "_P1_x"], PREFIX + "_P0_x")
        r = [noi, rows.derived(PREFIX + "_reportPeriodEndScheduledLoanBalanceAmount", D("10000000"), [], PREFIX + "_reportPeriodEndScheduledLoanBalanceAmount"),
             rows.derived(PREFIX + "_valuation", D("20000000"), [], PREFIX + "_valuation"),
             rows.note(PREFIX + "_annualization", "annual", []),
             split, d0, d1]
        result = cre_measures.measures(PREFIX, r, POLICY, "loan")
        ltv_date = self.row(result, PREFIX + "_ltv_date")
        self.assertEqual(ltv_date["text"], "mixed valuation dates: 2022-01-01, 2022-02-02")
        fallbacks = [x for x in result if x["id"] == PREFIX + "_fallback_ltv_date"]
        self.assertEqual(len(fallbacks), 1)
        self.assertEqual(fallbacks[0]["policy_line"], "fallback")

    def test_no_valuation_date_note(self):
        split = _note(PREFIX + "_split", "whole loan", split=False)
        r = [rows.derived(PREFIX + "_noi", D("1000000"), [], PREFIX + "_noi"),
             rows.derived(PREFIX + "_reportPeriodEndScheduledLoanBalanceAmount", D("10000000"), [], PREFIX + "_reportPeriodEndScheduledLoanBalanceAmount"),
             rows.derived(PREFIX + "_valuation", D("20000000"), [], PREFIX + "_valuation"),
             rows.note(PREFIX + "_annualization", "annual", []),
             split]
        result = cre_measures.measures(PREFIX, r, POLICY, "loan")
        ltv_date = self.row(result, PREFIX + "_ltv_date")
        self.assertEqual(ltv_date["text"], "not computed (valuation date missing)")

    def test_occupancy_uw_single(self):
        split = _note(PREFIX + "_split", "whole loan", split=False)
        pct = rows.derived(PREFIX + "_P0_physicalOccupancySecuritizationPercentage", D("0.95"), [], PREFIX + "_P0_physicalOccupancySecuritizationPercentage")
        noi = rows.derived(PREFIX + "_noi", D("1000000"), [PREFIX + "_P0_x"], PREFIX + "_P0_x")
        r = [pct, noi,
             rows.derived(PREFIX + "_reportPeriodEndScheduledLoanBalanceAmount", D("10000000"), [], PREFIX + "_reportPeriodEndScheduledLoanBalanceAmount"),
             rows.derived(PREFIX + "_valuation", D("20000000"), [], PREFIX + "_valuation"),
             rows.note(PREFIX + "_annualization", "annual", []),
             split]
        result = cre_measures.measures(PREFIX, r, POLICY, "loan")
        ou = self.row(result, PREFIX + "_occupancy_uw")
        self.assertEqual(ou["value"], D("0.95"))

    def test_noi_vs_uw(self):
        split = _note(PREFIX + "_split", "whole loan", split=False)
        noi = rows.derived(PREFIX + "_noi", D("1000000"), [PREFIX + "_P0_x"], PREFIX + "_P0_x")
        uw = rows.derived(PREFIX + "_noi_uw", D("2000000"), [], PREFIX + "_noi_uw")
        r = [noi, uw,
             rows.derived(PREFIX + "_reportPeriodEndScheduledLoanBalanceAmount", D("10000000"), [], PREFIX + "_reportPeriodEndScheduledLoanBalanceAmount"),
             rows.derived(PREFIX + "_valuation", D("20000000"), [], PREFIX + "_valuation"),
             rows.note(PREFIX + "_annualization", "annual", []),
             split]
        result = cre_measures.measures(PREFIX, r, POLICY, "loan")
        row = self.row(result, PREFIX + "_noi_vs_uw")
        self.assertEqual(row["value"], D("1000000") / D("2000000") - 1)
        self.assertEqual(row["formula"], PREFIX + "_noi / " + PREFIX + "_noi_uw - 1")

    def test_property_mode_no_dscr_uw(self):
        from crecredit import property_mode
        answers = {
            "city": "Ottawa", "country": "Canada", "property_type": "office",
            "currency": "CAD", "value_date": "2024-05-01", "value": 1000000,
            "loan_amount": 500000, "rate": 0.05, "interest_only": True,
            "annual_gross_rent": 100000, "annual_other_income": 0,
            "annual_operating_expenses": 40000, "occupancy": 0.9,
            "amortization_years": None, "maturity_date": None,
            "size": None, "size_unit": None, "property_name": None,
        }
        base = property_mode.base_rows(answers)
        drows = property_mode.data_rows(answers, "2024-01-01")
        result = cre_measures.measures("prop", base + drows, POLICY, "property")
        ids = [x["id"] for x in result]
        self.assertNotIn("prop_dscr_uw", ids)
        self.assertNotIn("prop_occupancy_uw", ids)
        self.assertNotIn("prop_noi_vs_uw", ids)
        self.assertIn("prop_breakeven_occupancy", ids)
        self.assertIn("prop_cap_rate", ids)


if __name__ == "__main__":
    unittest.main()
