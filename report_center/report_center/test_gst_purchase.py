from collections import Counter

import frappe
from frappe.tests.utils import FrappeTestCase
from frappe.utils import add_months, flt, getdate

from report_center.report_center.gst_purchase import (
	AMOUNTS,
	build_summary,
	get_item_rows,
	validate_filters,
)

G1, G2 = "06AAJCK9474A1ZF", "07AAJCK9474A1ZD"

CATEGORY_MAP = {
	"4": {
		"ITC Available": ["Import Of Goods", "All Other ITC"],
		"ITC Reversed": ["Others"],
		"Ineligible ITC": ["ITC restricted due to PoS rules"],
	},
	"5": {"Non-GST": ["Non-GST"]},
}


def line(gstin, section, category, sub, voucher, taxable=100.0, igst=18.0, voucher_type="Purchase Invoice"):
	return {
		"company_gstin": gstin,
		"section": section,
		"invoice_category": category,
		"invoice_sub_category": sub,
		"voucher_type": voucher_type,
		"voucher_no": voucher,
		"taxable_value": taxable,
		"igst_amount": igst,
		"cgst_amount": 0.0,
		"sgst_amount": 0.0,
		"cess_amount": 0.0,
		"total_tax": igst,
	}


def by_desc(rows, gstin):
	return {r["description"]: r for r in rows if r["company_gstin"] == gstin}


class TestBuildSummary(FrappeTestCase):
	def test_categories_sub_categories_and_net_itc(self):
		rows = [
			line(G1, "4", "ITC Available", "All Other ITC", "PI-1"),
			line(G1, "4", "ITC Available", "All Other ITC", "PI-1"),  # second line of the same invoice
			line(G1, "4", "ITC Available", "Import Of Goods", "BOE-1", igst=50, voucher_type="Bill of Entry"),
			line(G1, "4", "ITC Reversed", "Others", "PI-1", taxable=40, igst=7.2),
		]
		out = build_summary(rows, CATEGORY_MAP)
		got = by_desc(out, G1)

		self.assertEqual(got["ITC Available"]["no_of_records"], 2)  # PI-1 once, BOE-1
		self.assertEqual(got["ITC Available"]["igst_amount"], 18 + 18 + 50)
		self.assertEqual(got["All Other ITC"]["no_of_records"], 1)
		self.assertEqual(got["All Other ITC"]["indent"], 1)
		self.assertEqual(got["ITC Reversed"]["igst_amount"], 7.2)
		self.assertAlmostEqual(got["Net ITC Available"]["igst_amount"], 86 - 7.2)
		self.assertAlmostEqual(got["Net ITC Available"]["taxable_value"], 300 - 40)
		self.assertIsNone(got["Net ITC Available"]["no_of_records"])
		# order: category, its sub categories, then Net after ITC Reversed
		names = [r["description"] for r in out]
		self.assertLess(names.index("ITC Reversed"), names.index("Net ITC Available"))
		self.assertNotIn("Ineligible ITC", names)  # nothing in it: no row

	def test_each_gstin_on_its_own(self):
		rows = [
			line(G1, "4", "ITC Available", "All Other ITC", "PI-1"),
			line(G2, "4", "ITC Available", "All Other ITC", "PI-2", igst=99),
		]
		out = build_summary(rows, CATEGORY_MAP)
		self.assertEqual(by_desc(out, G1)["ITC Available"]["igst_amount"], 18)
		self.assertEqual(by_desc(out, G2)["ITC Available"]["igst_amount"], 99)
		self.assertEqual([r["company_gstin"] for r in out], sorted(r["company_gstin"] for r in out))

	def test_section_5_category_is_not_repeated_as_its_own_sub_category(self):
		out = build_summary([line(G1, "5", "Non-GST", "Non-GST", "PI-3")], CATEGORY_MAP)
		self.assertEqual([r["description"] for r in out], ["Non-GST"])

	def test_reversal_only(self):
		out = build_summary(
			[line(G1, "4", "ITC Reversed", "Others", "JV-1", voucher_type="Journal Entry")], CATEGORY_MAP
		)
		net = by_desc(out, G1)["Net ITC Available"]
		self.assertEqual(net["igst_amount"], -18)

	def test_totals_of_summary_equal_totals_of_lines(self):
		rows = [
			line(G1, "4", "ITC Available", "All Other ITC", "PI-1"),
			line(G1, "4", "ITC Available", "Import Of Goods", "BOE-1", igst=50, voucher_type="Bill of Entry"),
			line(G2, "5", "Non-GST", "Non-GST", "PI-4", igst=0),
		]
		out = build_summary(rows, CATEGORY_MAP)
		for field in AMOUNTS:
			top = sum(r[field] for r in out if r["indent"] == 0 and r["description"] != "Net ITC Available")
			self.assertAlmostEqual(top, sum(r[field] for r in rows))


class TestFilters(FrappeTestCase):
	def test_required_filters(self):
		for filters in (
			{},
			{"company": "X", "from_date": "2026-11-01"},
			{"from_date": "2026-11-01", "to_date": "2026-11-30"},
		):
			with self.assertRaises(frappe.ValidationError):
				validate_filters(filters)

	def test_bad_values(self):
		base = {"company": "X", "from_date": "2026-11-01", "to_date": "2026-11-30"}
		for bad in ({"from_date": "2026-12-01"}, {"filter_by": "Nope"}, {"section": "Nope"}):
			with self.assertRaises(frappe.ValidationError):
				validate_filters({**base, **bad})

	def test_defaults(self):
		f = validate_filters({"company": "X", "from_date": "2026-11-01", "to_date": "2026-11-30"})
		self.assertEqual((f.filter_by, f.section), ("ITC Claim Period", "All"))


class TestAgainstIndiaCompliance(FrappeTestCase):
	"""For every GSTIN, the lines here are exactly the lines of India Compliance's own register."""

	def test_lines_equal_india_compliance_register_per_gstin(self):
		try:
			from india_compliance.gst_india.report.gst_purchase_register.gst_purchase_register import (
				execute as india_compliance_register,
			)
		except ImportError:
			self.skipTest("India Compliance is not installed")

		last = frappe.db.sql(
			"select company, max(posting_date) from `tabPurchase Invoice` where docstatus=1 group by company order by 2 desc limit 1"
		)
		if not last:
			self.skipTest("no submitted Purchase Invoice on this site")
		company, last_date = last[0]

		for filter_by in ("Posting Date", "ITC Claim Period"):
			period = [add_months(getdate(last_date), -2), getdate(last_date)]
			mine = get_item_rows(
				validate_filters(
					{"company": company, "from_date": period[0], "to_date": period[1], "filter_by": filter_by}
				)
			)
			self.assertTrue(mine or filter_by == "ITC Claim Period", "no lines found")

			expected = Counter()
			for gstin in {row["company_gstin"] for row in mine}:
				for section in ("4", "5"):
					_, data = india_compliance_register(
						frappe._dict(
							company=company,
							date_range=period,
							filter_by=filter_by,
							company_gstin=gstin,
							summary_by="Summary by Item",
							sub_section=section,
							invoice_sub_category=None,
						)
					)
					expected.update(signature(gstin, section, d) for d in data)

			self.assertEqual(Counter(signature(r["company_gstin"], r["section"], r) for r in mine), expected)


def signature(gstin, section, row):
	return (
		gstin,
		section,
		row.get("invoice_sub_category"),
		row.get("voucher_type"),
		row.get("voucher_no"),
		row.get("item_code"),
		*(
			round(flt(row.get(field)), 2)
			for field in ("taxable_value", "igst_amount", "cgst_amount", "sgst_amount", "cess_amount")
		),
	)
