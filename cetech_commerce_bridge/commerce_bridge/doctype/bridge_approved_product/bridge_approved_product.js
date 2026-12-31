// Copyright (c) 2026, CETECH Ghana
// License: MIT. See license.txt

frappe.ui.form.on("Bridge Approved Product", {
	refresh(frm) {
		const text = {
			"On the Send List": __("Its newest approval was followed: the product is on the send list, or the shop has it already."),
			Waits: __("It is approved and cannot go yet. What it waits for stands below. Put that right; it is tried again within the hour."),
			"Left to a Person": __("Somebody decided about it. It goes by itself again after its next approval."),
		};
		const colour = { "On the Send List": "green", Waits: "orange", "Left to a Person": "gray" };
		frm.set_intro(text[frm.doc.state] || "", colour[frm.doc.state] || "gray");
		if (frm.doc.product_model) {
			frm.add_custom_button(__("Open the product"), () => frappe.set_route("pim-home", "product", frm.doc.product_model));
		}
	},
});
