// Copyright (c) 2026, CETECH Ghana
// License: MIT. See license.txt

// What the shop sold of one business's goods, at the till and online (Frank, 20 Dec 2026). Read only.
frappe.query_reports["Shop Sales of Our Goods"] = {
	filters: [
		{
			fieldname: "business",
			label: __("Our company"),
			fieldtype: "Link",
			options: "Company",
			reqd: 1,
			default: frappe.defaults.get_user_default("Company"),
		},
		{
			fieldname: "from_date",
			label: __("From"),
			fieldtype: "Date",
			reqd: 1,
			default: frappe.datetime.add_days(frappe.datetime.get_today(), -6),
		},
		{
			fieldname: "to_date",
			label: __("To"),
			fieldtype: "Date",
			reqd: 1,
			default: frappe.datetime.get_today(),
		},
		{
			fieldname: "commerce_platform",
			label: __("Commerce platform"),
			fieldtype: "Select",
			options: ["", "ERPNext till", "ERPNext desk", "Medusa", "WooCommerce"].join("\n"),
		},
	],
};
