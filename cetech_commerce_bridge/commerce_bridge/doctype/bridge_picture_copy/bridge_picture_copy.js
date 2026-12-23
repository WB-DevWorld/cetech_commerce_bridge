// Copyright (c) 2026, CETECH Ghana
// License: MIT. See license.txt

frappe.ui.form.on("Bridge Picture Copy", {
	refresh(frm) {
		if (!["PIM Manager", "System Manager"].some((role) => frappe.user.has_role(role))) return;
		frm.add_custom_button(__("Delete now"), () => {
			frappe.confirm(
				__("Delete this copy from the public picture store? It is refused while a product, an Item or a shop still uses it."),
				() =>
					frappe.call({
						method: "cetech_commerce_bridge.picture_store.cleaning.delete_now",
						args: { name: frm.doc.name },
						freeze: true,
						callback: () => frappe.set_route("List", "Bridge Picture Copy"),
					})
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
