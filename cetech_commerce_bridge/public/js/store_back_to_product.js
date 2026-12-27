// Copyright (c) 2026, CETECH Ghana
// License: MIT. See license.txt

// Whoever comes from a product's page in the PIM to write its delivery wish, or the shop's delivery
// set-up, reads on the form what it is for and gets back to the step they came from. Before this the
// browser's Back was the only way, and after a save nothing said that the job was done.
//
// The way back is the last page of a product that this browser tab showed: shop and market are in its
// address. Somebody who opened the form from its list came from no product and sees no line.
;(function (root, factory) {
	const api = factory();
	if (typeof module === "object" && module.exports) module.exports = api;
	if (root.frappe && root.frappe.ui && root.frappe.ui.form) api.wire(root);
})(typeof globalThis !== "undefined" ? globalThis : this, function () {
	"use strict";

	const WISH = "Bridge Product Delivery";
	const SET_UP = "Bridge Delivery Set Up";

	// The product's page before this form: its parts after pim-home, or null. A form reached from
	// another list in between is no part of that task any more.
	function cameFrom(history) {
		for (let at = (history || []).length - 1; at >= 0; at -= 1) {
			const route = history[at] || [];
			if (route[0] === "Form" && (route[1] === WISH || route[1] === SET_UP)) continue;
			const page = route.indexOf("pim-home");
			return page !== -1 && route[page + 1] === "product" && route[page + 2] ? route.slice(page) : null;
		}
		return null;
	}

	function lineHtml(at, esc, t) {
		const about =
			at.doctype === WISH
				? t("How this one product is delivered, where it differs from the shop's set-up. Choose the wish and press Save.")
				: t("What the shop offers for delivery and pick-up. It counts once a PIM Manager has checked it.");
		return (
			'<div class="cb-guide" role="region" aria-label="' +
			esc(t("Where this form stands on the way")) +
			'"><p class="cb-guide-title">' +
			esc(at.saved ? t("Saved") : t("You came from the product's page")) +
			"</p><p>" +
			esc(at.saved ? t("The product's page shows it now.") : about) +
			'</p><div class="cb-guide-ways">' +
			// A link and no button: Frappe puts the cursor in the first box of a new form, and a button would take it.
			'<a class="btn btn-sm ' +
			(at.saved ? "btn-primary" : "btn-default") +
			'" href="/desk/' +
			esc(at.back.map(encodeURIComponent).join("/")) +
			'" data-back-to-product>' +
			esc(t("Return to the product")) +
			"</a></div></div>"
		);
	}

	function mount(frm, scope) {
		const wrapper = frm.$wrapper || scope.$(frm.wrapper);
		wrapper.find(".cb-guide").remove();
		const back = cameFrom(scope.frappe.route_history);
		if (!back) return;
		const line = lineHtml({ doctype: frm.doctype, back: back, saved: Boolean(frm.cetech_saved_here) }, scope.frappe.utils.escape_html, scope.__);
		wrapper.find(".form-layout").first().prepend(line);
		if (scope.storeGuidedLead) scope.storeGuidedLead.drawn(frm, scope.$);
	}

	function wire(root) {
		[WISH, SET_UP].forEach((doctype) => {
			root.frappe.ui.form.on(doctype, {
				onload(frm) {
					frm.cetech_saved_here = false;
				},
				after_save(frm) {
					frm.cetech_saved_here = true;
					mount(frm, root);
				},
				refresh(frm) {
					mount(frm, root);
				},
			});
		});
	}

	return { SET_UP: SET_UP, WISH: WISH, cameFrom: cameFrom, lineHtml: lineHtml, mount: mount, wire: wire };
});
