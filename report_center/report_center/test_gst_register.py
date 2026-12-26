from collections import defaultdict

import frappe
from frappe.tests.utils import FrappeTestCase
from frappe.utils import add_months, flt, getdate

from report_center.report_center.gst_register import CATEGORY_SQL, validate_filters
from report_center.report_center.report.gst_sales_register_all_gstins import (
	gst_sales_register_all_gstins as summary_report,
)
from report_center.report_center.report.gst_sales_register_item_wise_all_gstins import (
	gst_sales_register_item_wise_all_gstins as item_report,
)

REGISTERED = "29AAAAA0000A1Z5"

# a registered B2B sale from Haryana to Karnataka, 1,000 in total
SALE = {
	"ecommerce_gstin": "",
	"is_reverse_charge": 0,
	"place_of_supply": "29-Karnataka",
	"gst_category": "Registered Regular",
	"is_return": 0,
	"is_debit_note": 0,
	"billing_address_gstin": REGISTERED,
	"company_gstin": "06AAJCK9474A1ZF",
	"base_rounded_total": 1000,
	"base_grand_total": 1000,
	"posting_date": "2026-11-10",
	"gst_treatment": "Taxable",
}


def category_of(**changes) -> str:
	"""Run the report's category expression on one invoice line made of literals, with no tables."""
	row = {**SALE, **changes}
	si = ", ".join(f"%({key})s AS {key}" for key in row if key != "gst_treatment")
	return frappe.db.sql(
		f"SELECT {CATEGORY_SQL} FROM (SELECT {si}) si, (SELECT %(gst_treatment)s AS gst_treatment) sii",
		row,
	)[0][0]


class TestCategory(FrappeTestCase):
	def test_registered_customer_is_b2b(self):
		self.assertEqual(category_of(), "B2B, SEZ, DE")

	def test_nil_rated_beats_b2b(self):
		self.assertEqual(category_of(gst_treatment="Nil-Rated"), "Nil-Rated, Exempted, Non-GST")
		self.assertEqual(category_of(gst_treatment="Exempted"), "Nil-Rated, Exempted, Non-GST")

	def test_ecommerce_reverse_charge(self):
		self.assertEqual(
			category_of(ecommerce_gstin="07AAAAA0000A1Z5", is_reverse_charge=1),
			"Supplies through E-Commerce Operators (RCM)",
		)

	def test_b2c_large_is_interstate_and_above_the_limit(self):
		large = {"billing_address_gstin": "", "base_rounded_total": 150000}
		self.assertEqual(category_of(**large), "B2C (Large)")
		# same state: not large
		self.assertEqual(category_of(**large, place_of_supply="06-Haryana"), "B2C (Others)")
		# below the limit
		self.assertEqual(category_of(billing_address_gstin="", base_rounded_total=90000), "B2C (Others)")
		# the limit was 2.5 lakh until 31-07-2024
		self.assertEqual(category_of(**large, posting_date="2024-07-31"), "B2C (Others)")
		self.assertEqual(category_of(**large, posting_date="2024-08-01"), "B2C (Large)")

	def test_exports(self):
		export = {"place_of_supply": "96-Other Countries", "gst_category": "Overseas"}
		self.assertEqual(category_of(billing_address_gstin="", **export), "Exports")
		# an export is never B2B, even with a GSTIN on the billing address, nor Nil-Rated
		self.assertEqual(category_of(**export), "Exports")
		self.assertEqual(category_of(gst_treatment="Nil-Rated", **export), "Exports")

	def test_credit_and_debit_notes(self):
		self.assertEqual(category_of(is_return=1), "Credit/Debit Notes (Registered)")
		self.assertEqual(category_of(is_debit_note=1), "Credit/Debit Notes (Registered)")
		# small unregistered returns net off in B2C (Others), as in GSTR-1
		self.assertEqual(category_of(is_return=1, billing_address_gstin=""), "B2C (Others)")
		self.assertEqual(
			category_of(is_return=1, billing_address_gstin="", base_rounded_total=150000),
			"Credit/Debit Notes (Unregistered)",
		)


class TestFilters(FrappeTestCase):
	def test_company_and_dates_are_required(self):
		for filters in (
			{},
			{"company": "X", "from_date": "2026-11-01"},
			{"from_date": "2026-11-01", "to_date": "2026-11-30"},
		):
			with self.assertRaises(frappe.ValidationError):
				validate_filters(filters)

	def test_from_date_after_to_date(self):
		with self.assertRaises(frappe.ValidationError):
			validate_filters({"company": "X", "from_date": "2026-12-01", "to_date": "2026-11-30"})


class TestReportsAgree(FrappeTestCase):
	"""On whatever invoices the site holds, the summary is the item-wise report grouped."""

	def test_summary_equals_item_wise_grouped(self):
		last = frappe.db.sql(
			"select company, max(posting_date) from `tabSales Invoice` where docstatus=1 group by company order by 2 desc limit 1"
		)
		if not last:
			self.skipTest("no submitted Sales Invoice on this site")
		company, last_date = last[0]
		filters = {"company": company, "from_date": add_months(getdate(last_date), -2), "to_date": last_date}

		_, items = item_report.execute(filters)
		_, summary = summary_report.execute(filters)

		grouped, invoices = defaultdict(lambda: defaultdict(float)), defaultdict(set)
		for row in items:
			key = (row["company_gstin"], row["category"])
			invoices[key].add(row["invoice"])
			for field in ("taxable_value", "igst_amount", "cgst_amount", "sgst_amount", "total_cess_amount"):
				grouped[key][field] += flt(row[field])

		self.assertEqual({(r["company_gstin"], r["category"]) for r in summary}, set(grouped))
		for row in summary:
			key = (row["company_gstin"], row["category"])
			self.assertEqual(row["no_of_records"], len(invoices[key]))
			for field, total in grouped[key].items():
				self.assertAlmostEqual(flt(row[field]), total, places=2, msg=f"{key} {field}")
