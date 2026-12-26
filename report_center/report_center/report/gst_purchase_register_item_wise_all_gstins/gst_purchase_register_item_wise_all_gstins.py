# Copyright (c) 2026, Report Center and contributors
# For license information, please see license.txt

"""GST Purchase Register, item wise: every inward supply line with its GSTR-3B category and GST."""

from report_center.report_center.gst_purchase import get_item_rows, validate_filters


def execute(filters=None):
	filters = validate_filters(filters)
	return get_columns(), get_item_rows(filters)


def get_columns() -> list[dict]:
	amount = {"fieldtype": "Currency", "width": 120}
	return [
		{"fieldname": "company_gstin", "label": "Company GSTIN", "fieldtype": "Data", "width": 160},
		{"fieldname": "section", "label": "GSTR-3B Section", "fieldtype": "Data", "width": 90},
		{"fieldname": "invoice_category", "label": "Category", "fieldtype": "Data", "width": 130},
		{"fieldname": "invoice_sub_category", "label": "Sub Category", "fieldtype": "Data", "width": 240},
		{"fieldname": "voucher_type", "label": "Voucher Type", "fieldtype": "Data", "width": 130},
		{
			"fieldname": "voucher_no",
			"label": "Voucher No",
			"fieldtype": "Dynamic Link",
			"options": "voucher_type",
			"width": 160,
		},
		{"fieldname": "posting_date", "label": "Posting Date", "fieldtype": "Date", "width": 100},
		{"fieldname": "supplier_name", "label": "Supplier Name", "fieldtype": "Data", "width": 180},
		{"fieldname": "supplier_gstin", "label": "Supplier GSTIN", "fieldtype": "Data", "width": 160},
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
		{"fieldname": "uom", "label": "UOM", "fieldtype": "Data", "width": 90},
		{"fieldname": "gst_rate", "label": "GST Rate", "fieldtype": "Percent", "width": 80},
		{"fieldname": "taxable_value", "label": "Taxable Value", **amount},
		{"fieldname": "cgst_amount", "label": "CGST Amount", **amount},
		{"fieldname": "sgst_amount", "label": "SGST Amount", **amount},
		{"fieldname": "igst_amount", "label": "IGST Amount", **amount},
		{"fieldname": "cess_amount", "label": "Cess Amount", **amount},
		{"fieldname": "total_tax", "label": "Total Tax", **amount},
		{"fieldname": "total_amount", "label": "Total Amount", **amount},
	]
