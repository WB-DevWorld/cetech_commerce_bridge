// Copyright (c) 2026, CETECH Ghana
// License: MIT. See license.txt

function delete_copy(frm, also_ordered) {
	frappe.call({
		method: "cetech_commerce_bridge.picture_store.cleaning.delete_now",
		args: { name: frm.doc.name, also_ordered: also_ordered },
		freeze: true,
		callback: (answer) => {
			const orders = (answer && answer.message && answer.message.orders) || [];
			if (!orders.length) return frappe.set_route("List", "Bridge Picture Copy");
			frappe.confirm(
				__(
					"Customers still see this picture in past orders, such as {0}. Delete it all the same? Those orders then show no picture.",
					[frappe.utils.escape_html(orders.join(", "))]
				),
				() => delete_copy(frm, 1)
			);
		},
	});
}

frappe.ui.form.on("Bridge Picture Copy", {
	refresh(frm) {
		if (!["PIM Manager", "System Manager"].some((role) => frappe.user.has_role(role))) return;
		frm.add_custom_button(__("Delete now"), () => {
			frappe.confirm(
				__("Delete this copy from the public picture store? It is refused while a product, an Item or a shop still uses it."),
				() => delete_copy(frm, 0)
			);
		});
		if (frm.doc.state !== "Failed") return;
		frm.add_custom_button(__("Try again"), () => {
			frappe.call({
				method: "cetech_commerce_bridge.picture_store.copies.try_again",
				args: { name: frm.doc.name },
				freeze: true,
				callback: () => frm.reload_doc(),
			});
		});
	},
});
