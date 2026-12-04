// Copyright (c) 2026, CETECH Ghana
// License: MIT. See license.txt

// A store customer's B2BKing group shows by its name at the store with its number beside it, as
// the server reads it from the store connection's table. The re-run of the test sheets of
// 4 Dec 2026 read the number alone (49242).
(function (root, factory) {
	const api = factory();
	if (typeof module === "object" && module.exports) {
		module.exports = api;
	}
	if (root.frappe && root.frappe.ui && root.frappe.ui.form) {
		root.frappe.ui.form.on("Bridge Store Customer", {
			setup() {
				api.mount(root.frappe);
			},
		});
	}
})(typeof globalThis !== "undefined" ? globalThis : this, function () {
	"use strict";

	// The words for the group: the server's name and number, or the number when it sent none.
	function groupWords(value, doc) {
		const label = doc && doc.__onload && doc.__onload.b2bking_group_label;
		return label || (value ? String(value) : "");
	}

	// Frappe takes a field's own formatter from the record type's fields wherever it shows the box.
	function mount(frappe) {
		const fields = frappe.meta && frappe.meta.docfield_map && frappe.meta.docfield_map["Bridge Store Customer"];
		if (fields && fields.b2bking_group && !fields.b2bking_group.formatter) {
			fields.b2bking_group.formatter = function (value, df, options, doc) {
				return groupWords(value, doc);
			};
		}
	}

	return { groupWords: groupWords, mount: mount };
});
