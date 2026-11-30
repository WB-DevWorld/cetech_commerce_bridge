// Copyright (c) 2026, CETECH Ghana
// License: MIT. See license.txt

frappe.ui.form.on("Bridge Intake Batch", {
	refresh(frm) {
		const may =
			frappe.session.user === "Administrator" || frappe.user.has_role("PIM Manager") || frappe.user.has_role("System Manager");
		if (frm.doc.status === "Done") {
			frm.set_intro(
				frm.doc.action === "Take In As Imported"
					? __("These store products were taken into the PIM as imported draft products by a run of Take in as imported, with their text, pictures and items. Made by This Batch lists each record. Undo this batch removes them and what was listed about them, as long as none has been sent for review. An ERPNext Item that already existed is never removed.")
					: frm.doc.action === "Take In As New"
					? __("These store products were made in the PIM as new draft products, with their items and ERPNext Items. Made by This Batch lists each record. Undo this batch removes them, as long as none is in use or approved.")
					: frm.doc.action === "Confirm Matches"
					? __("These store products were matched to PIM products, and the store's number for each was kept in the PIM. Undo this batch puts them back as they were.")
					: __("These store products were left for later. Undo this batch puts them back as waiting."),
				"blue"
			);
			if (may) {
				frm.add_custom_button(__("Undo this batch"), () =>
					frappe.confirm(__("Put these {0} store products back as they were before this batch?", [frm.doc.item_count]), () =>
						frappe.call({
							method: "cetech_commerce_bridge.woocommerce.intake.undo_batch",
							args: { batch: frm.doc.name },
							freeze: true,
							callback(r) {
								if (r.message === "Started") {
									frappe.show_alert({
										message: __("Being undone in the background. Load the page again in a few minutes."),
										indicator: "blue",
									});
								}
								frm.reload_doc();
							},
						})
					)
				);
			}
		} else {
			frm.set_intro(__("This batch was undone."), "gray");
		}
		if (frm.doc.status === "Done" && frm.doc.undo_note) {
			// While it is being undone in the background, or why the undo did not go through.
			frm.set_intro(frm.doc.undo_note, "orange");
		}
	},
});
