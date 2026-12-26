// Copyright (c) 2026, Report Center and contributors
// For license information, please see license.txt

frappe.query_reports["GST Purchase Register Item Wise All GSTINs"] = {
	filters: [
		{
			fieldname: "company",
			label: __("Company"),
			fieldtype: "Link",
			options: "Company",
			default: frappe.defaults.get_user_default("Company"),
			reqd: 1,
		},
		{
			fieldname: "from_date",
			label: __("From Date"),
			fieldtype: "Date",
			default: frappe.datetime.month_start(),
			reqd: 1,
		},
		{
			fieldname: "to_date",
			label: __("To Date"),
			fieldtype: "Date",
			default: frappe.datetime.get_today(),
			reqd: 1,
		},
		{
			fieldname: "filter_by",
			label: __("Filter By"),
			fieldtype: "Select",
			options: ["ITC Claim Period", "Posting Date"],
			default: "ITC Claim Period",
			reqd: 1,
		},
		{
			fieldname: "section",
			label: __("Section"),
			fieldtype: "Select",
			options: ["All", "ITC (GSTR-3B 4)", "Nil Rated, Exempt, Non-GST (GSTR-3B 5)"],
			default: "All",
		},
	],
	formatter: function (value, row, column, data, default_formatter) {
		value = default_formatter(value, row, column, data);
		if (data && data.indent === 0 && column.fieldname === "description") {
			value = "<b>" + value + "</b>";
		}
		return value;
	},
};
