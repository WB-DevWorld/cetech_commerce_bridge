// Copyright (c) 2026, CETECH Ghana
// License: MIT. See license.txt

// The send list: each line shows its status in the colour the page of the change uses.
frappe.listview_settings["Bridge Outgoing Change"] = {
	add_fields: ["status", "held_for", "id_problem"],
	get_indicator(doc) {
		const colour = {
			Waiting: "blue",
			Sending: "blue",
			Sent: "green",
			"Will Retry": "orange",
			"Needs Attention": "red",
			"Not Confirmed": "red",
			Replaced: "gray",
			Cancelled: "gray",
		};
		if (doc.status === "Sent" && doc.id_problem) {
			// It reached the store, but a person has to look at the store's reference.
			return [__("Sent, Reference Problem"), "orange", "status,=,Sent"];
		}
		return [__(doc.status), colour[doc.status] || "gray", "status,=," + doc.status];
	},
};
