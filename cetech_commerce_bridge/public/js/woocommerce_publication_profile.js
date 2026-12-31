// The store profile form: which records its boxes offer, the button that captures a plan, and
// the button that puts the product on the send list. This script saves nothing by itself and
// sends nothing to a store: the send list does, when the store allows it.

;(function (root, factory) {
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
				api.addSendButton(frm, root.frappe);
				api.addCategoriesButton(frm, root.frappe);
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

	function mayManage(frappe) {
		return (
			frappe.session.user === "Administrator" ||
			frappe.user.has_role("PIM Manager") ||
			frappe.user.has_role("System Manager")
		);
	}

	// Words for what Send to the store did, from the server's answer.
	function sentWords(answer) {
		const listed = (answer && answer.listed) || 0;
		const already = (answer && answer.already) || 0;
		// The server's own words when the product waits for the shop's delivery set-up (delivery_setup.py).
		// And for how many the company that sells there has no SKU of its own yet (woocommerce/shop_skus.py).
		const waits = ["waits", "skus"].map((key) => (answer && answer[key] ? " " + answer[key] : "")).join("");
		if (!listed && already) {
			return __("This product is already on the send list as it is now. Nothing new was added.") + waits;
		}
		if (listed === 1) {
			return (
				__(
					"1 change put on the send list. It goes to the store when it is Live and its connection allows sending; until then it waits, and the list says why."
				) + waits
			);
		}
		return (
			__(
				"{0} changes put on the send list. They go to the store when it is Live and its connection allows sending; until then they wait, and the list says why.",
				[listed]
			) + waits
		);
	}

	function addSendButton(frm, frappe) {
		if (!mayManage(frappe) || frm.is_new()) {
			return;
		}
		frm.add_custom_button(
			__("Send to the store"),
			() => {
				frappe.confirm(
					__(
						"Put this product on the send list for {0}? A product the store does not have is created there as a hidden draft. One it has is changed: its words, pictures and categories, never its price, stock or whether it shows.",
						[frm.doc.external_instance]
					),
					() => {
						frappe.call({
							method: "cetech_commerce_bridge.woocommerce.publishing.send_to_store",
							args: { profile_name: frm.doc.name },
							freeze: true,
							callback(response) {
								if (response.message) {
									frappe.msgprint({
										title: __("On the send list"),
										message: sentWords(response.message),
										indicator: "blue",
									});
								}
							},
						});
					}
				);
			},
			__("Publication")
		);
	}

	function categoryWords(answer) {
		const listed = (answer && answer.listed) || 0;
		const already = (answer && answer.already) || 0;
		if (!listed && !already) {
			return __("The store has every category this product needs. Nothing was added.");
		}
		if (!listed) {
			return __("These categories are already on the send list. Nothing new was added.");
		}
		return __(
			"Categories put on the send list: {0}. Each goes after the one above it. When they are at the store, use Send to the store.",
			[listed]
		);
	}

	function addCategoriesButton(frm, frappe) {
		if (!mayManage(frappe) || frm.is_new()) {
			return;
		}
		frm.add_custom_button(
			__("Send missing categories"),
			() => {
				frappe.confirm(
					__(
						"Create at {0} the categories this product needs and the store does not have? A category the store already has under the same name is not made twice: it is mapped on The Map instead.",
						[frm.doc.external_instance]
					),
					() => {
						frappe.call({
							method: "cetech_commerce_bridge.woocommerce.publishing.send_missing_categories",
							args: { profile_name: frm.doc.name },
							freeze: true,
							callback(response) {
								if (response.message) {
									frappe.msgprint({
										title: __("Categories"),
										message: categoryWords(response.message),
										indicator: "blue",
									});
								}
							},
						});
					}
				);
			},
			__("Publication")
		);
	}

	return {
		categoryWords: categoryWords,
		addCategoriesButton: addCategoriesButton,
		sentWords: sentWords,
		addSendButton: addSendButton,
		listingFilters: listingFilters,
		surfaceFilters: surfaceFilters,
		setQueries: setQueries,
		addCaptureButton: addCaptureButton,
	};
});
