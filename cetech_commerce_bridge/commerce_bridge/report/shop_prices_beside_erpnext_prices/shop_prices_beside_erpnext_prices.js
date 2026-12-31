// Copyright (c) 2026, CETECH Ghana
// License: MIT. See license.txt

// What a WooCommerce shop shows beside what ERPNext would send. Reads only.
frappe.query_reports["Shop Prices Beside ERPNext Prices"] = {
	filters: [
		{
			fieldname: "store",
			label: __("Shop"),
			fieldtype: "Link",
			options: "PIM External Instance",
			reqd: 1,
		},
		{
			fieldname: "price_list",
			label: __("Another Price List"),
			fieldtype: "Link",
			options: "Price List",
			get_query: () => ({ filters: { selling: 1, enabled: 1 } }),
		},
		{
			fieldname: "show",
			label: __("Show"),
			fieldtype: "Select",
			options: [
				{ value: "", label: __("What needs a look") },
				{ value: "Everything", label: __("Everything") },
				{ value: "Would change", label: __("Would change") },
				{ value: "ERPNext's price is 1.00", label: __("ERPNext's price is 1.00") },
				{ value: "No price at the shop", label: __("No price at the shop") },
				{ value: "No price in ERPNext", label: __("No price in ERPNext") },
				{ value: "No ERPNext Item for it", label: __("No ERPNext Item for it") },
				{ value: "A sale price made at the shop", label: __("A sale price made at the shop") },
			],
		},
	],
};
