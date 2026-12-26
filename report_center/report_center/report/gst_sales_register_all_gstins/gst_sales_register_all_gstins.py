# Copyright (c) 2026, Report Center and contributors
# For license information, please see license.txt

"""GST Sales Register: taxable value and GST per company GSTIN and GSTR-1 category."""

from report_center.report_center.gst_register import get_summary_rows, validate_filters


def execute(filters=None):
	filters = validate_filters(filters)
	return get_columns(), get_summary_rows(filters)


def get_columns() -> list[dict]:
	amount = {"fieldtype": "Currency", "width": 140}
	return [
		{"fieldname": "company_gstin", "label": "Company GSTIN", "fieldtype": "Data", "width": 180},
		{"fieldname": "category", "label": "Category", "fieldtype": "Data", "width": 260},
		{"fieldname": "no_of_records", "label": "No. of Records", "fieldtype": "Int", "width": 120},
		{"fieldname": "taxable_value", "label": "Taxable Value", **amount},
		{"fieldname": "igst_amount", "label": "IGST Amount", **amount},
		{"fieldname": "cgst_amount", "label": "CGST Amount", **amount},
		{"fieldname": "sgst_amount", "label": "SGST Amount", **amount},
		{"fieldname": "total_cess_amount", "label": "Total Cess Amount", **amount},
	]
