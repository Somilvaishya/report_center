# Copyright (c) 2026, Report Center and contributors
# For license information, please see license.txt

"""GST Sales Register, item wise: every Sales Invoice line with its GSTR-1 category and GST."""

from report_center.report_center.gst_register import get_item_rows, validate_filters


def execute(filters=None):
	filters = validate_filters(filters)
	return get_columns(), get_item_rows(filters)


def get_columns() -> list[dict]:
	amount = {"fieldtype": "Currency", "width": 120}
	return [
		{"fieldname": "company_gstin", "label": "Company GSTIN", "fieldtype": "Data", "width": 160},
		{
			"fieldname": "invoice",
			"label": "Invoice Number",
			"fieldtype": "Link",
			"options": "Sales Invoice",
			"width": 150,
		},
		{"fieldname": "posting_date", "label": "Posting Date", "fieldtype": "Date", "width": 100},
		{"fieldname": "customer_name", "label": "Customer Name", "fieldtype": "Data", "width": 180},
		{
			"fieldname": "item_code",
			"label": "Item Code",
			"fieldtype": "Link",
			"options": "Item",
			"width": 150,
		},
		{
			"fieldname": "gst_hsn_code",
			"label": "HSN Code",
			"fieldtype": "Link",
			"options": "GST HSN Code",
			"width": 100,
		},
		{"fieldname": "qty", "label": "Qty", "fieldtype": "Float", "width": 80},
		{"fieldname": "uom", "label": "UOM", "fieldtype": "Data", "width": 80},
		{"fieldname": "gst_treatment", "label": "GST Treatment", "fieldtype": "Data", "width": 110},
		{"fieldname": "category", "label": "Category", "fieldtype": "Data", "width": 240},
		{"fieldname": "taxable_value", "label": "Taxable Value", **amount},
		{"fieldname": "igst_amount", "label": "IGST Amount", **amount},
		{"fieldname": "cgst_amount", "label": "CGST Amount", **amount},
		{"fieldname": "sgst_amount", "label": "SGST Amount", **amount},
		{"fieldname": "total_cess_amount", "label": "Total Cess Amount", **amount},
		{"fieldname": "is_return", "label": "Is Return", "fieldtype": "Check", "width": 80},
		{"fieldname": "is_debit_note", "label": "Is Debit Note", "fieldtype": "Check", "width": 90},
	]
