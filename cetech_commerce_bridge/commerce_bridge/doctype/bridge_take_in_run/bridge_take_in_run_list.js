// Copyright (c) 2026, CETECH Ghana
// License: MIT. See license.txt

frappe.listview_settings["Bridge Take-In Run"] = {
	add_fields: ["status"],
	get_indicator(doc) {
		const colour = { Waiting: "blue", Running: "blue", Finished: "green", Stopped: "gray", Failed: "red" };
		return [__(doc.status), colour[doc.status] || "gray", "status,=," + doc.status];
	},
};
