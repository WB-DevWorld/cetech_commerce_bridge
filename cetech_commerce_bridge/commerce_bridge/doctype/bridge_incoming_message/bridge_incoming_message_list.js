// Copyright (c) 2026, CETECH Ghana
// License: MIT. See license.txt

// The incoming list: each line shows its status in the colour the page of the message uses.
frappe.listview_settings["Bridge Incoming Message"] = {
	add_fields: ["status", "held_for"],
	get_indicator(doc) {
		const colour = {
			Received: "blue",
			"Being Handled": "blue",
			Handled: "green",
			"Will Retry": "orange",
			"Needs Attention": "red",
			"Set Aside": "gray",
		};
		return [__(doc.status), colour[doc.status] || "gray", "status,=," + doc.status];
	},
};
