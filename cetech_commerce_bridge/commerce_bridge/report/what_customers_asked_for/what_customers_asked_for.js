// Copyright (c) 2026, CETECH Ghana
// License: MIT. See license.txt

// What customers asked for and could not get, added up for whoever buys. Read only.
frappe.query_reports["What Customers Asked For"] = {
	filters: [
		{
			fieldname: "company",
			label: __("Company"),
			fieldtype: "Link",
			options: "Company",
		},
		{
			fieldname: "from_date",
			label: __("Asked From"),
			fieldtype: "Date",
			default: frappe.datetime.add_months(frappe.datetime.get_today(), -3),
		},
		{
			fieldname: "to_date",
			label: __("Asked Until"),
			fieldtype: "Date",
			default: frappe.datetime.get_today(),
		},
	],
};
