// Copyright (c) 2026, CETECH Ghana
// License: MIT. See license.txt

// ERPNext Items whose code says what the item is (decision D21), and store products sold with a
// pack or quantity choice (decision D22). Read only: nothing is given a new code.
frappe.query_reports["Codes That Say Something"] = {
	filters: [
		{
			fieldname: "what",
			label: __("Show"),
			fieldtype: "Select",
			options: ["", "ERPNext Items", "Store products"].join("\n"),
		},
		{
			fieldname: "store",
			label: __("Store"),
			fieldtype: "Link",
			options: "PIM External Instance",
		},
		{
			fieldname: "taken_in_only",
			label: __("Only Items of products taken in"),
			fieldtype: "Check",
		},
	],
};
