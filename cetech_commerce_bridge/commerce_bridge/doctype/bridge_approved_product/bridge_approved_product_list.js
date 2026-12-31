// Copyright (c) 2026, CETECH Ghana
// License: MIT. See license.txt

// What became of each approval at the shops that are sent approved products by themselves.
frappe.listview_settings["Bridge Approved Product"] = {
	add_fields: ["state"],
	get_indicator(doc) {
		const colour = { "On the Send List": "green", Waits: "orange", "Left to a Person": "gray" };
		return [__(doc.state), colour[doc.state] || "gray", "state,=," + doc.state];
	},
};
