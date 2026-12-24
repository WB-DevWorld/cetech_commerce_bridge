// Copyright (c) 2026, CETECH Ghana
// License: MIT. See license.txt

// A day's sales, cost of goods and gross profit by company, shop and storefront, or low stock. Read only.
frappe.query_reports["Daily Sales and Profit"] = {
	filters: [
		{
			fieldname: "view",
			label: __("Show"),
			fieldtype: "Select",
			options: ["Sales and profit", "Low stock"].join("\n"),
			default: "Sales and profit",
			reqd: 1,
		},
		{
			fieldname: "company",
			label: __("Company"),
			fieldtype: "Link",
			options: "Company",
		},
		{
			fieldname: "from_date",
			label: __("From"),
			fieldtype: "Date",
			reqd: 1,
			default: frappe.datetime.get_today(),
		},
		{
			fieldname: "to_date",
			label: __("To"),
			fieldtype: "Date",
			reqd: 1,
			default: frappe.datetime.get_today(),
		},
		{
			fieldname: "group_by",
			label: __("Group by"),
			fieldtype: "Select",
			options: ["Shop and storefront", "Shop", "Storefront", "Company"].join("\n"),
			default: "Shop and storefront",
		},
	],
};
