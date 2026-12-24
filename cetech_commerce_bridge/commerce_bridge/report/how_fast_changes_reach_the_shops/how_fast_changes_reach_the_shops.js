// Copyright (c) 2026, CETECH Ghana
// License: MIT. See license.txt

// How long changes take from here to each shop. Read only.
frappe.query_reports["How Fast Changes Reach the Shops"] = {
	filters: [
		{
			fieldname: "store",
			label: __("Shop"),
			fieldtype: "Link",
			options: "PIM External Instance",
		},
		{
			fieldname: "days",
			label: __("Days to Look Back (at Most 90)"),
			fieldtype: "Int",
			default: 7,
		},
	],
};
