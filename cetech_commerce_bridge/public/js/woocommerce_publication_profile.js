// The store profile form: which records its boxes offer, and the button that captures a plan.
// This script saves nothing by itself and sends nothing to a store.

(function (root, factory) {
	const api = factory();
	if (typeof module === "object" && module.exports) {
		module.exports = api;
	}
	root.cetechBridgeProfile = api;
	if (root.frappe && root.frappe.ui && root.frappe.ui.form) {
		root.frappe.ui.form.on("PIM WooCommerce Publication Profile", {
			setup(frm) {
				api.setQueries(frm);
			},
			refresh(frm) {
				api.addCaptureButton(frm, root.frappe);
			},
		});
	}
})(typeof globalThis !== "undefined" ? globalThis : this, function () {
	"use strict";

	function filled(value) {
		return typeof value === "string" && value.trim() !== "";
	}

	// A profile is one product in one place in one language, and the server refuses a listing
	// that is anything else. The box offers only the listings that can be saved. A part of the
	// profile that is not chosen yet does not narrow the list.
	function listingFilters(doc) {
		const filters = {};
		["product_model", "sales_surface", "locale"].forEach(function (fieldname) {
			if (doc && filled(doc[fieldname])) {
				filters[fieldname] = doc[fieldname];
			}
		});
		return filters;
	}

	// A sales surface belongs to one external instance; the server refuses a pair that does not
	// match.
	function surfaceFilters(doc) {
		return doc && filled(doc.external_instance) ? { external_instance: doc.external_instance } : {};
	}

	function setQueries(frm) {
		if (!frm || typeof frm.set_query !== "function") {
			return;
		}
		frm.set_query("listing", "participating_listings", function () {
			return { filters: listingFilters(frm.doc) };
		});
		frm.set_query("sales_surface", function () {
			return { filters: surfaceFilters(frm.doc) };
		});
	}

	function addCaptureButton(frm, frappe) {
		const allowed =
			frappe.session.user === "Administrator" ||
			frappe.user.has_role("PIM Manager") ||
			frappe.user.has_role("System Manager");
		if (!allowed || frm.is_new()) {
			return;
		}
		frm.add_custom_button(
			__("Capture plan for review"),
			() => {
				frappe.call({
					method: "cetech_commerce_bridge.woocommerce.plan_snapshots.capture_woocommerce_plan",
					args: { profile_name: frm.doc.name },
					freeze: true,
					callback(response) {
						if (response.message) {
							frappe.set_route("Form", "PIM WooCommerce Plan Snapshot", response.message);
						}
					},
				});
			},
			__("Publication")
		);
	}

	return {
		listingFilters: listingFilters,
		surfaceFilters: surfaceFilters,
		setQueries: setQueries,
		addCaptureButton: addCaptureButton,
	};
});
