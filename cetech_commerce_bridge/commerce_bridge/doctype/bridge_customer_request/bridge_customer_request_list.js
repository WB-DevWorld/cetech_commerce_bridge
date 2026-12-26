// Copyright (c) 2026, CETECH Ghana
// License: MIT. See license.txt

// The list of customer requests: where each one stands, in its own colour. Green means the goods are
// here and somebody has to tell the customer. Purple means the goods are here for a line an online shop
// answers for itself: the shop tells its customers, and nobody here has to ring anyone. `indicator`
// decides it and touches no screen.
(function (root, factory) {
	const api = factory();
	if (typeof module === "object" && module.exports) {
		module.exports = api;
	}
	if (root.frappe && root.frappe.listview_settings) {
		root.frappe.listview_settings["Bridge Customer Request"] = {
			add_fields: ["status"],
			get_indicator(doc) {
				return api.indicator(doc.status, root.__);
			},
		};
	}
})(typeof globalThis !== "undefined" ? globalThis : this, function () {
	const COLOURS = {
		New: "gray",
		"Waits for the product to be added": "orange",
		"In stock, tell the customer": "green",
		"In stock, the shop tells its customers": "purple",
		"On a Material Request": "blue",
		"Arrived, tell the customer": "green",
		"Arrived, the shop tells its customers": "purple",
		"Customer told": "darkgrey",
		"Closed without goods": "darkgrey",
	};

	// What Frappe's list wants: the words, the colour, and the filter a press on it sets.
	function indicator(status, translate) {
		const words = typeof translate === "function" ? translate(status) : status;
		return [words, COLOURS[status] || "gray", "status,=," + status];
	}

	return { COLOURS: COLOURS, indicator: indicator };
});
