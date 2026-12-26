# Copyright (c) 2026, Report Center and contributors
# For license information, please see license.txt

"""GST Purchase Register: ITC and nil rated / non-GST purchases per company GSTIN and GSTR-3B category."""

from report_center.report_center.gst_purchase import get_summary_rows, validate_filters


def execute(filters=None):
	filters = validate_filters(filters)
	return get_columns(), get_summary_rows(filters)


def get_columns() -> list[dict]:
	amount = {"fieldtype": "Currency", "width": 130}
	return [
		{"fieldname": "company_gstin", "label": "Company GSTIN", "fieldtype": "Data", "width": 170},
		{"fieldname": "description", "label": "Category", "fieldtype": "Data", "width": 360},
		{"fieldname": "no_of_records", "label": "No. of Records", "fieldtype": "Int", "width": 110},
		{"fieldname": "taxable_value", "label": "Taxable Value", **amount},
		{"fieldname": "igst_amount", "label": "IGST Amount", **amount},
		{"fieldname": "cgst_amount", "label": "CGST Amount", **amount},
		{"fieldname": "sgst_amount", "label": "SGST Amount", **amount},
		{"fieldname": "cess_amount", "label": "Cess Amount", **amount},
		{"fieldname": "total_tax", "label": "Total Tax", **amount},
	]
