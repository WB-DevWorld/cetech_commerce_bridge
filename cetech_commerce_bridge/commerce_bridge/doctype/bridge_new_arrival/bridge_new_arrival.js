// Copyright (c) 2026, CETECH Ghana
// License: MIT. See license.txt

frappe.ui.form.on("Bridge New Arrival", {
	refresh(frm) {
		const text = {
			"Not Complete Yet": __("The shop has it, and customers do not see it yet. What is missing stands below. It is looked at again every five minutes."),
			"Going on Sale": __("It is complete and is about to go on sale."),
			"On Sale": __("Customers can see it at the shop. From here on only people change that."),
			"Left to a Person": __("The store app does not put it on sale. A person publishes it at the shop."),
			"No Longer at the Shop": __("The shop does not have it any more."),
		};
		const colour = { "Not Complete Yet": "orange", "Going on Sale": "blue", "On Sale": "green" };
		frm.set_intro(text[frm.doc.state] || "", colour[frm.doc.state] || "gray");
		if (frm.doc.product_model) {
			frm.add_custom_button(__("Open the product"), () => frappe.set_route("pim-home", "product", frm.doc.product_model));
		}
		const may =
			frappe.session.user === "Administrator" ||
			frappe.user.has_role("PIM Manager") ||
			frappe.user.has_role("System Manager");
		if (may && ["Not Complete Yet", "Going on Sale"].includes(frm.doc.state)) {
			frm.add_custom_button(__("Leave it to a person"), () =>
				frappe.call({
					method: "cetech_commerce_bridge.woocommerce.arrivals.leave_to_a_person",
					args: { names: [frm.doc.name] },
					freeze: true,
					callback: () => frm.reload_doc(),
				})
			);
		}
	},
});
