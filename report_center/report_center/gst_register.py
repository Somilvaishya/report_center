"""Shared logic of the GST Sales Register reports.

Both reports read submitted Sales Invoices item by item and put each line in a GSTR-1 style category.
The category is decided in one SQL expression, used by both, so the summary can never disagree with
the item-wise report.

Invoices whose billing GSTIN is the company's own GSTIN are left out: those are transfers between the
company's own GSTINs, not sales.

Needs India Compliance (company_gstin, billing_address_gstin, gst_treatment and the item-wise tax
amounts are its fields).
"""

import frappe
from frappe import _
from frappe.core.doctype.user_permission.user_permission import get_user_permissions
from frappe.permissions import get_allowed_docs_for_doctype
from frappe.utils import getdate

# Large B2C invoices: above Rs 2.5 lakh up to 31-07-2024, above Rs 1 lakh after that.
CATEGORY_SQL = """
	CASE
		WHEN (IFNULL(si.ecommerce_gstin,'') != '' AND si.is_reverse_charge = 1)
			THEN 'Supplies through E-Commerce Operators (RCM)'
		WHEN (IFNULL(sii.gst_treatment,'') IN ('Nil-Rated','Exempted','Non-GST')
			AND NOT (si.place_of_supply = '96-Other Countries' AND si.gst_category = 'Overseas'))
			THEN 'Nil-Rated, Exempted, Non-GST'
		WHEN (si.is_return = 0 AND si.is_debit_note = 0 AND IFNULL(si.billing_address_gstin,'') != ''
			AND NOT (si.place_of_supply = '96-Other Countries' AND si.gst_category = 'Overseas'))
			THEN 'B2B, SEZ, DE'
		WHEN (si.is_return = 0 AND si.is_debit_note = 0
			AND IFNULL(si.billing_address_gstin,'') = ''
			AND NOT (si.place_of_supply = '96-Other Countries' AND si.gst_category = 'Overseas')
			AND si.place_of_supply IS NOT NULL
			AND LEFT(si.company_gstin,2) != LEFT(si.place_of_supply,2)
			AND ABS(IFNULL(NULLIF(si.base_rounded_total,0), si.base_grand_total)) >
				(CASE WHEN si.posting_date <= '2024-07-31' THEN 250000 ELSE 100000 END))
			THEN 'B2C (Large)'
		WHEN (si.is_return = 0 AND si.is_debit_note = 0
			AND si.place_of_supply = '96-Other Countries' AND si.gst_category = 'Overseas')
			THEN 'Exports'
		WHEN (IFNULL(si.billing_address_gstin,'') = ''
			AND NOT (si.place_of_supply = '96-Other Countries' AND si.gst_category = 'Overseas')
			AND NOT (
				si.place_of_supply IS NOT NULL
				AND LEFT(si.company_gstin,2) != LEFT(si.place_of_supply,2)
				AND ABS(IFNULL(NULLIF(si.base_rounded_total,0), si.base_grand_total)) >
					(CASE WHEN si.posting_date <= '2024-07-31' THEN 250000 ELSE 100000 END)
			))
			THEN 'B2C (Others)'
		WHEN IFNULL(si.billing_address_gstin,'') != ''
			THEN 'Credit/Debit Notes (Registered)'
		ELSE 'Credit/Debit Notes (Unregistered)'
	END
"""

CESS_SQL = "(IFNULL(sii.cess_amount,0) + IFNULL(sii.cess_non_advol_amount,0))"

FROM_WHERE = """
	FROM `tabSales Invoice` si
	INNER JOIN `tabSales Invoice Item` sii ON sii.parent = si.name
	WHERE si.docstatus = 1
		AND si.is_opening != 'Yes'
		AND IFNULL(si.billing_address_gstin,'') != IFNULL(si.company_gstin,'')
		AND si.company = %(company)s
		AND si.posting_date BETWEEN %(from_date)s AND %(to_date)s
"""

INDIA_COMPLIANCE_FIELDS = (
	("Sales Invoice", "company_gstin"),
	("Sales Invoice", "billing_address_gstin"),
	("Sales Invoice", "place_of_supply"),
	("Sales Invoice Item", "gst_treatment"),
	("Sales Invoice Item", "igst_amount"),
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

	allowed = get_allowed_docs_for_doctype(get_user_permissions().get("Company", []), "Company")
	if allowed and filters.company not in allowed:
		frappe.throw(_("You are not permitted to view {0}").format(filters.company), frappe.PermissionError)

	for doctype, fieldname in INDIA_COMPLIANCE_FIELDS:
		if not frappe.db.has_column(doctype, fieldname):
			frappe.throw(
				_("This report needs India Compliance: {0} has no field {1}.").format(doctype, fieldname)
			)

	return filters


def get_item_rows(filters: frappe._dict) -> list[dict]:
	return frappe.db.sql(
		f"""
		SELECT
			si.company_gstin AS company_gstin,
			si.name AS invoice,
			si.posting_date AS posting_date,
			si.customer_name AS customer_name,
			sii.item_code AS item_code,
			sii.gst_hsn_code AS gst_hsn_code,
			sii.qty AS qty,
			sii.uom AS uom,
			IFNULL(sii.gst_treatment,'Not Defined') AS gst_treatment,
			{CATEGORY_SQL} AS category,
			sii.taxable_value AS taxable_value,
			sii.igst_amount AS igst_amount,
			sii.cgst_amount AS cgst_amount,
			sii.sgst_amount AS sgst_amount,
			{CESS_SQL} AS total_cess_amount,
			CASE WHEN si.is_return = 1 THEN 1 ELSE 0 END AS is_return,
			CASE WHEN si.is_debit_note = 1 THEN 1 ELSE 0 END AS is_debit_note
		{FROM_WHERE}
		ORDER BY si.posting_date DESC, si.name, sii.item_code
		""",
		filters,
		as_dict=True,
	)


def get_summary_rows(filters: frappe._dict) -> list[dict]:
	return frappe.db.sql(
		f"""
		SELECT
			t.company_gstin AS company_gstin,
			t.category AS category,
			COUNT(DISTINCT t.invoice) AS no_of_records,
			SUM(t.taxable_value) AS taxable_value,
			SUM(t.igst_amount) AS igst_amount,
			SUM(t.cgst_amount) AS cgst_amount,
			SUM(t.sgst_amount) AS sgst_amount,
			SUM(t.total_cess_amount) AS total_cess_amount
		FROM (
			SELECT
				si.name AS invoice,
				si.company_gstin AS company_gstin,
				{CATEGORY_SQL} AS category,
				sii.taxable_value AS taxable_value,
				sii.igst_amount AS igst_amount,
				sii.cgst_amount AS cgst_amount,
				sii.sgst_amount AS sgst_amount,
				{CESS_SQL} AS total_cess_amount
			{FROM_WHERE}
		) t
		GROUP BY t.company_gstin, t.category
		ORDER BY t.company_gstin, t.category
		""",
		filters,
		as_dict=True,
	)
