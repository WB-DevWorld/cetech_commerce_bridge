// Copyright (c) 2026, CETECH Ghana
// License: MIT. See license.txt

frappe.ui.form.on("Bridge Picture Copy", {
	refresh(frm) {
		if (frm.doc.state !== "Failed" || !["PIM Manager", "System Manager"].some((role) => frappe.user.has_role(role))) return;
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
