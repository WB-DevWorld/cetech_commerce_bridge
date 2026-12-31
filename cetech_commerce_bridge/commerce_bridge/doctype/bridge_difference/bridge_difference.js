// Copyright (c) 2026, CETECH Ghana
// License: MIT. See license.txt

frappe.ui.form.on("Bridge Difference", {
	refresh(frm) {
		const text = {
			Open: __("Found by the regular comparison. Look at the store and the PIM, put it right where it needs it, then mark it."),
			Seen: __("A person is on it. Mark it resolved when it is put right."),
			Resolved: __("Put right, or found to need nothing. The Note says which."),
			"No Longer True": __("The last comparison did not find this again."),
		};
		const colour = { Open: "red", Seen: "orange", Resolved: "green", "No Longer True": "gray" };
		frm.set_intro(text[frm.doc.state] || "", colour[frm.doc.state] || "gray");
		const may =
			frappe.session.user === "Administrator" ||
			frappe.user.has_role("PIM Manager") ||
			frappe.user.has_role("System Manager");
		if (!may || !["Open", "Seen"].includes(frm.doc.state)) {
			return;
		}
		const mark = (state) =>
			frappe.prompt(
				[{ fieldname: "note", fieldtype: "Small Text", label: __("Note"), reqd: state === "Resolved" ? 1 : 0 }],
				(values) =>
					frappe.call({
						method: "cetech_commerce_bridge.woocommerce.comparison.mark",
						args: { names: [frm.doc.name], state: state, note: values.note },
						callback: () => frm.reload_doc(),
					}),
				state === "Seen" ? __("Mark seen") : __("Mark resolved")
			);
		// A price at a WooCommerce shop (woocommerce/numbers_compared.py). A Medusa shop's names a product
		// of the PIM, and goes again with the product.
		// Once it was sent again, only when a later comparison still finds the other price.
		const found_since = !frm.doc.decided_on || frm.doc.last_found_on > frm.doc.decided_on;
		if (frm.doc.kind === "Price Differs at the Store" && frm.doc.pim_doctype === "Item" && found_since) {
			frm.add_custom_button(__("Send ERPNext's price again"), () =>
				frappe.call({
					method: "cetech_commerce_bridge.woocommerce.numbers_compared.send_price_again",
					args: { difference: frm.doc.name },
					freeze: true,
					callback(r) {
						if (r.message) {
							frm.reload_doc();
							frappe.show_alert({
								message: __("ERPNext's price is on the send list. It goes to the shop within a minute or two."),
								indicator: "green",
							});
						}
					},
				})
			).addClass("btn-primary");
		}
		if (frm.doc.state === "Open") {
			frm.add_custom_button(__("Mark seen"), () => mark("Seen"));
		}
		frm.add_custom_button(__("Mark resolved"), () => mark("Resolved"));
	},
});
