// Copyright (c) 2026, CETECH Ghana
// License: MIT. See license.txt

// The holding list of a store's products: each line in the colour of how it matched.
frappe.listview_settings["Bridge Store Product"] = {
	add_fields: ["match_status", "gone_from_store"],
	get_indicator(doc) {
		if (doc.gone_from_store) {
			return [__("Gone From the Store"), "gray", "gone_from_store,=,1"];
		}
		const colour = {
			"Not Matched Yet": "blue",
			Matched: "green",
			"More Than One Possible": "orange",
			"No Match": "red",
			"No SKU": "red",
		};
		return [__(doc.match_status), colour[doc.match_status] || "gray", "match_status,=," + doc.match_status];
	},
};
