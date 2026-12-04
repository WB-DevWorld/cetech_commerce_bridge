// Copyright (c) 2026, CETECH Ghana
// License: MIT. See license.txt

// A price line's Up to Quantity says "No upper limit" where it holds 0, the store app's way of
// keeping a quantity price with no end. The re-run of the test sheets of 4 Dec 2026 (Q.3) read
// "Up to Quantity 0" as "up to nothing". The line under the box says what that means, and only
// there: the review of 0.13.1 found it under a line that ends at 9 as well.
(function (root, factory) {
	const api = factory();
	if (typeof module === "object" && module.exports) {
		module.exports = api;
	}
	if (root.frappe && root.frappe.ui && root.frappe.ui.form) {
		root.frappe.ui.form.on("Bridge Store Price Line", {
			setup() {
				api.mount(root.frappe);
			},
			refresh(frm) {
				api.showHelp(frm);
			},
		});
	}
})(typeof globalThis !== "undefined" ? globalThis : this, function () {
	"use strict";

	const DOCTYPE = "Bridge Store Price Line";
	const NO_UPPER_LIMIT = "No upper limit";
	const NO_UPPER_LIMIT_HELP = "No upper limit: the quantity price holds however many are bought.";

	// The words for an Up to Quantity: null when the number itself is to be shown.
	function upToWords(value) {
		return Number(value) ? null : NO_UPPER_LIMIT;
	}

	// The line under Up to Quantity: only where the box says No upper limit, and empty under a number.
	function upToHelp(value) {
		return upToWords(value) ? NO_UPPER_LIMIT_HELP : "";
	}

	function showHelp(frm) {
		if (!frm || typeof frm.set_df_property !== "function") {
			return;
		}
		const help = upToHelp(frm.doc && frm.doc.to_quantity);
		frm.set_df_property("to_quantity", "description", help ? translate(help) : "");
	}

	// Frappe's frappe.format takes a field's own formatter from the record type's fields, so the
	// line's page shows the words wherever it shows the box.
	function mount(frappe) {
		const fields = frappe.meta && frappe.meta.docfield_map && frappe.meta.docfield_map[DOCTYPE];
		const field = fields && fields.to_quantity;
		if (!field || field.formatter) {
			return;
		}
		field.formatter = function (value, df, options, doc) {
			const words = upToWords(value);
			if (words) {
				return translate(words);
			}
			return frappe.form.formatters.Float(value, df, options, doc);
		};
	}

	function translate(text) {
		return typeof globalThis.__ === "function" ? globalThis.__(text) : text;
	}

	return {
		NO_UPPER_LIMIT: NO_UPPER_LIMIT,
		NO_UPPER_LIMIT_HELP: NO_UPPER_LIMIT_HELP,
		upToWords: upToWords,
		upToHelp: upToHelp,
		showHelp: showHelp,
		mount: mount,
	};
});
