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
		if (!frm.doc.enabled) return;
		if (frm.doc.copy_from_sites) {
			frm.add_custom_button(
				__("Copy linked pictures"),
				() =>
					frappe.call({
						method: "cetech_commerce_bridge.picture_store.copies.copy_linked_pictures",
						freeze: true,
						callback({ message }) {
							if (!message) return;
							frappe.msgprint(
								__("{0} are being copied, {1} were there already, and {2} are on websites not named here.", [
									message.asked,
									message.ready,
									message.elsewhere,
								])
							);
						},
					}),
				__("Pictures that are links")
			);
		}
		frm.add_custom_button(
			__("Show the copies on Items"),
			() =>
				frappe.confirm(
					__("Each Item whose picture is a link will show the copy in this store, if it is there. Go on?"),
					() =>
						frappe.call({
							method: "cetech_commerce_bridge.picture_store.copies.show_copies_on_items",
							freeze: true,
							callback({ message }) {
								frappe.msgprint(__("Items changed: {0}", [message || 0]));
							},
						})
				),
			__("Pictures that are links")
		);
		frm.add_custom_button(
			__("Clean up now"),
			() =>
				frappe.confirm(
					__("Every copy that nothing has used for {0} days is deleted from the bucket now, however many there are. Go on?", [
						frm.doc.clean_up_after_days || 1,
					]),
					() =>
						frappe.call({
							method: "cetech_commerce_bridge.picture_store.cleaning.clean_up_now",
							callback: () =>
								frappe.show_alert(__("Started. Reload this page in a few minutes to see what it did.")),
						})
				),
			__("Clean-up")
		);
		frm.add_custom_button(
			__("This site owns the bucket"),
			() =>
				frappe.confirm(
					__("Only for the real site, after its web address changed. A practice site needs a bucket of its own. Go on?"),
					() =>
						frappe.call({
							method: "cetech_commerce_bridge.picture_store.cleaning.own_the_store",
							freeze: true,
							callback: () => frappe.show_alert(__("Noted in the bucket.")),
						})
				),
			__("Clean-up")
		);
	},
});
