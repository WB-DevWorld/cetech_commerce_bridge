// Copyright (c) 2026, CETECH Ghana
// License: MIT. See license.txt

// The page of one store product: its intake steps. `describe` decides which apply.
(function (root, factory) {
	const api = factory();
	if (typeof module === "object" && module.exports) {
		module.exports = api;
	}
	root.cetechBridgeStoreProduct = api;
	if (root.frappe && root.frappe.ui && root.frappe.ui.form) {
		root.frappe.ui.form.on("Bridge Store Product", {
			refresh(frm) {
				api.mount(frm);
			},
		});
	}
})(typeof globalThis !== "undefined" ? globalThis : this, function () {
	const METHODS = {
		confirm: "cetech_commerce_bridge.woocommerce.intake.confirm_matches",
		later: "cetech_commerce_bridge.woocommerce.intake.leave_for_later",
		take_in: "cetech_commerce_bridge.woocommerce.take_in.take_in_as_new",
	};

	function describe(doc, canDecide) {
		if (!doc || !canDecide || doc.kind === "Variation" || doc.gone_from_store) {
			return { buttons: [] };
		}
		if ((doc.intake_state || "Waiting") !== "Waiting") {
			return { buttons: [] };
		}
		const buttons = [];
		if (doc.suggested_model) {
			buttons.push("confirm");
		}
		buttons.push("choose", "take_in", "later");
		return { buttons: buttons };
	}

	function mount(frm) {
		const frappe = globalThis.frappe;
		const canDecide =
			frappe.session.user === "Administrator" ||
			frappe.user.has_role("PIM Manager") ||
			frappe.user.has_role("System Manager");
		const view = describe(frm.doc, canDecide);
		const call = (method, args) =>
			frappe.call({ method: method, args: Object.assign({ names: [frm.doc.name] }, args), freeze: true, callback: () => frm.reload_doc() });
		if (view.buttons.includes("confirm")) {
			frm.add_custom_button(__("Confirm the suggested PIM product"), () => call(METHODS.confirm, {}), __("Intake"));
		}
		if (view.buttons.includes("choose")) {
			frm.add_custom_button(
				__("Match to another PIM product"),
				() =>
					frappe.prompt(
						[{ fieldname: "pim_product", fieldtype: "Link", options: "PIM Product Model", label: __("PIM Product"), reqd: 1 }],
						(values) => call(METHODS.confirm, { pim_product: values.pim_product }),
						__("Match to another PIM product"),
						__("Match")
					),
				__("Intake")
			);
		}
		if (view.buttons.includes("take_in")) {
			frm.add_custom_button(
				__("Take in as new"),
				() =>
					frappe.confirm(
						__("Make this store product in the PIM as a new draft product, with its items and their ERPNext Items? It can be undone from its intake batch."),
						() => call(METHODS.take_in, {})
					),
				__("Intake")
			);
		}
		if (view.buttons.includes("later")) {
			frm.add_custom_button(__("Leave for later"), () => call(METHODS.later, {}), __("Intake"));
		}
	}

	return { METHODS: METHODS, describe: describe, mount: mount };
});
