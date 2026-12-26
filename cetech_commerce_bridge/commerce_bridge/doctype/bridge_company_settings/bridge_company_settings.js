// Copyright (c) 2026, CETECH Ghana
// License: MIT. See license.txt

// The full form of one company's settings for the whole company or for one place. People work on
// the page Company Settings; this form is where every detail is. It offers the way back to that page.

(function (root, factory) {
	const api = factory();
	if (typeof module === "object" && module.exports) {
		module.exports = api;
	}
	if (root.frappe && root.frappe.ui && root.frappe.ui.form) {
		root.frappe.ui.form.on("Bridge Company Settings", {
			refresh(frm) {
				api.offer_the_page(frm, root);
			},
		});
	}
})(typeof globalThis !== "undefined" ? globalThis : this, function () {
	"use strict";

	const PAGE = "company-settings";
	// The same name the page keeps its company under (page/company_settings/company_settings.js).
	const KEPT = "cetech_company_settings_company";
	const LEVELS = {
		Storefront: ["storefronts", "storefront"],
		Location: ["locations", "location"],
		Market: ["markets", "market"],
		Country: ["countries", "country"],
	};

	// Where on the page Company Settings this record is shown.
	function route(doc) {
		const level = LEVELS[doc.level];
		const target = level && doc[level[1]];
		return target ? [PAGE, level[0], target] : [PAGE];
	}

	function offer_the_page(frm, scope) {
		if (frm.is_new()) return;
		frm.add_custom_button(scope.__("Back to Company Settings"), function () {
			try {
				if (scope.localStorage) scope.localStorage.setItem(KEPT, frm.doc.company);
			} catch (error) {
				// A browser that keeps nothing: the page opens with the person's own company.
			}
			scope.frappe.set_route.apply(scope.frappe, route(frm.doc));
		});
	}

	return { offer_the_page: offer_the_page, route: route };
});
