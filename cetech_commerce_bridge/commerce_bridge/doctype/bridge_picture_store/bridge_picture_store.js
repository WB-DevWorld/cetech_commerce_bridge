// Copyright (c) 2026, CETECH Ghana
// License: MIT. See license.txt

frappe.ui.form.on("Bridge Picture Store", {
	refresh(frm) {
		if (!frappe.user.has_role("System Manager")) return;
		frm.add_custom_button(__("Test the store"), () => {
			if (frm.is_dirty()) {
				frappe.msgprint(__("Save first, then test."));
				return;
			}
			frappe.call({
				method: "cetech_commerce_bridge.picture_store.copies.test_picture_store",
				freeze: true,
				freeze_message: __("Storing a test file..."),
				callback({ message }) {
					if (!message) return;
					frappe.msgprint({ message: message.message, indicator: message.ok ? "green" : "red" });
				},
			});
		});
	},
});
