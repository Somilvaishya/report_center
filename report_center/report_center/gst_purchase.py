"""Shared logic of the GST Purchase Register reports.

India Compliance already decides how each inward supply is classified for GSTR-3B (ITC Available,
ITC Reversed, Ineligible ITC, Nil Rated / Exempt, Non-GST, with Bill of Entry, Journal Entry reversals and
ISD invoices). These reports run that same engine, once, for every GSTIN of the company, so the numbers
agree with India Compliance's own GST Purchase Register and with GSTR-3B.

India Compliance's register has to be run one GSTIN at a time. These put all GSTINs in one list.
Purchases from the company's own GSTIN (transfers between its own GSTINs) are left out by the engine.
"""

from collections import defaultdict

import frappe
from frappe import _
from frappe.core.doctype.user_permission.user_permission import get_user_permissions
from frappe.permissions import get_allowed_docs_for_doctype
from frappe.utils import getdate

NO_GSTIN = "No GSTIN"
FILTER_BY = ("ITC Claim Period", "Posting Date")

# the Section filter: label -> GSTR-3B sections
SECTIONS = {
	"All": ("4", "5"),
	"ITC (GSTR-3B 4)": ("4",),
	"Nil Rated, Exempt, Non-GST (GSTR-3B 5)": ("5",),
}

AMOUNTS = ("taxable_value", "igst_amount", "cgst_amount", "sgst_amount", "cess_amount", "total_tax")

ITEM_FIELDS = (
	"company_gstin",
	"section",
	"invoice_category",
	"invoice_sub_category",
	"voucher_type",
	"voucher_no",
	"posting_date",
	"supplier_gstin",
	"supplier_name",
	"item_code",
	"gst_hsn_code",
	"qty",
	"uom",
	"gst_rate",
	*AMOUNTS,
	"total_amount",
)


def validate_filters(filters) -> frappe._dict:
	filters = frappe._dict(filters or {})

	for fieldname, label in (
		("company", _("Company")),
		("from_date", _("From Date")),
		("to_date", _("To Date")),
	):
		if not filters.get(fieldname):
			frappe.throw(_("{0} is required").format(label))

	if getdate(filters.from_date) > getdate(filters.to_date):
		frappe.throw(_("From Date cannot be after To Date"))

	filters.filter_by = filters.filter_by or FILTER_BY[0]
	if filters.filter_by not in FILTER_BY:
		frappe.throw(_("Filter By must be one of: {0}").format(", ".join(FILTER_BY)))

	filters.section = filters.section or "All"
	if filters.section not in SECTIONS:
		frappe.throw(_("Section must be one of: {0}").format(", ".join(SECTIONS)))

	allowed = get_allowed_docs_for_doctype(get_user_permissions().get("Company", []), "Company")
	if allowed and filters.company not in allowed:
		frappe.throw(_("You are not permitted to view {0}").format(filters.company), frappe.PermissionError)

	return filters


def get_engine(filters: frappe._dict):
	try:
		from india_compliance.gst_india.utils.gstr3b.gstr3b_inward_data import GSTR3BInwardInvoices
	except ImportError:
		frappe.throw(_("This report needs India Compliance (GSTR-3B inward supplies)."))

	# no company_gstin: the engine then takes every GSTIN of the company
	return GSTR3BInwardInvoices(
		frappe._dict(
			company=filters.company,
			from_date=filters.from_date,
			to_date=filters.to_date,
			filter_by=filters.filter_by,
			company_gstin=None,
		)
	)


def get_item_rows(filters: frappe._dict) -> list[dict]:
	"""One row per invoice line, as India Compliance classifies it, for all GSTINs and the chosen sections."""
	engine = get_engine(filters)

	rows = []
	for section in SECTIONS[filters.section]:
		for row in engine.get_section_data(section):
			row["section"] = section
			rows.append(row)

	set_missing_company_gstin(rows)
	set_supplier_names(rows)

	rows = [{field: row.get(field) for field in ITEM_FIELDS} for row in rows]
	for row in rows:
		row["company_gstin"] = row["company_gstin"] or NO_GSTIN
		for field in (*AMOUNTS, "total_amount"):
			row[field] = row[field] or 0

	return sorted(
		rows,
		key=lambda r: (
			r["company_gstin"],
			r["section"],
			r["invoice_sub_category"] or "",
			str(r["posting_date"]),
			r["voucher_no"] or "",
		),
	)


def set_missing_company_gstin(rows: list[dict]) -> None:
	"""The engine does not select company_gstin for Journal Entries (ITC reversals); read it off the voucher."""
	missing = defaultdict(set)
	for row in rows:
		if not row.get("company_gstin") and row.get("voucher_no"):
			missing[row["voucher_type"]].add(row["voucher_no"])

	found = {}
	for doctype, names in missing.items():
		if not frappe.db.has_column(doctype, "company_gstin"):
			continue
		for d in get_in_chunks(doctype, names, ["name", "company_gstin"]):
			found[(doctype, d.name)] = d.company_gstin

	for row in rows:
		if not row.get("company_gstin"):
			row["company_gstin"] = found.get((row.get("voucher_type"), row.get("voucher_no")))


def set_supplier_names(rows: list[dict]) -> None:
	names = {row["voucher_no"] for row in rows if row.get("voucher_type") == "Purchase Invoice"}
	supplier = {
		d.name: d.supplier_name for d in get_in_chunks("Purchase Invoice", names, ["name", "supplier_name"])
	}
	for row in rows:
		if row.get("voucher_type") == "Purchase Invoice":
			row["supplier_name"] = supplier.get(row["voucher_no"])


def get_in_chunks(doctype: str, names, fields: list[str], chunk: int = 500) -> list:
	names = sorted(names)
	out = []
	for start in range(0, len(names), chunk):
		out.extend(
			frappe.get_all(doctype, filters={"name": ("in", names[start : start + chunk])}, fields=fields)
		)
	return out


# ------------------------------------------------------------------ summary


def get_summary_rows(filters: frappe._dict) -> list[dict]:
	from india_compliance.gst_india.utils.gstr3b.gstr3b_inward_data import INWARD_SECTION_SUB_CATEGORY_MAP

	return build_summary(get_item_rows(filters), INWARD_SECTION_SUB_CATEGORY_MAP)


def build_summary(rows: list[dict], category_map: dict[str, dict[str, list[str]]]) -> list[dict]:
	"""Per company GSTIN: each category with its sub categories, as in India Compliance's Overview.

	`rows` are item rows. A record is a voucher, counted once however many lines it has. Under
	section 4 a "Net ITC Available" row (ITC Available less ITC Reversed) follows ITC Reversed.
	"""
	by_gstin = defaultdict(list)
	for row in rows:
		by_gstin[row["company_gstin"]].append(row)

	out = []
	for gstin in sorted(by_gstin):
		sub = defaultdict(lambda: {"vouchers": set(), **dict.fromkeys(AMOUNTS, 0.0)})
		for row in by_gstin[gstin]:
			bucket = sub[(row["section"], row["invoice_sub_category"])]
			bucket["vouchers"].add((row["voucher_type"], row["voucher_no"]))
			for field in AMOUNTS:
				bucket[field] += row[field] or 0

		for section, categories in category_map.items():
			totals = {}
			for category, sub_categories in categories.items():
				present = [(name, sub[(section, name)]) for name in sub_categories if (section, name) in sub]
				if not present:
					continue

				header = total_row(gstin, category, 0, [bucket for _name, bucket in present])
				out.append(header)
				totals[category] = header
				# a category holding only its namesake (section 5) needs no second row
				if [name for name, _bucket in present] != [category]:
					out.extend(total_row(gstin, name, 1, [bucket]) for name, bucket in present)

				if category == "ITC Reversed" and section == "4":
					out.append(net_itc_row(gstin, totals))

			if section == "4" and "ITC Reversed" not in totals and "ITC Available" in totals:
				out.append(net_itc_row(gstin, totals))

	return out


def total_row(gstin: str, description: str, indent: int, buckets: list[dict]) -> dict:
	row = {"company_gstin": gstin, "description": description, "indent": indent}
	row["no_of_records"] = len(set().union(*(bucket["vouchers"] for bucket in buckets)))
	for field in AMOUNTS:
		row[field] = sum(bucket[field] for bucket in buckets)
	return row


def net_itc_row(gstin: str, totals: dict[str, dict]) -> dict:
	available, reversed_ = totals.get("ITC Available"), totals.get("ITC Reversed")
	row = {"company_gstin": gstin, "description": "Net ITC Available", "indent": 0, "no_of_records": None}
	for field in AMOUNTS:
		row[field] = (available[field] if available else 0) - (reversed_[field] if reversed_ else 0)
	return row
