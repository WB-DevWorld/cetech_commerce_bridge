// Copyright (c) 2026, CETECH Ghana
// License: MIT. See license.txt

// The page of one intake batch: what it did, and Undo this batch. `undoQuestion` says it in words
// and touches no screen.
(function (root, factory) {
	const api = factory();
	if (typeof module === "object" && module.exports) {
		module.exports = api;
	}
	root.cetechBridgeIntakeBatch = api;
	if (root.frappe && root.frappe.ui && root.frappe.ui.form) {
		root.frappe.ui.form.on("Bridge Intake Batch", {
			refresh(frm) {
				api.mount(frm);
			},
		});
	}
})(typeof globalThis !== "undefined" ? globalThis : this, function () {
	const UNDO = "cetech_commerce_bridge.woocommerce.intake.undo_batch";

	// The walk of 30 Nov 2026 saw "Put these 1 store products back ...".
	function undoQuestion(count) {
		if (count === 1) {
			return translate("Put this store product back as it was before this batch?");
		}
		return translate("Put these {0} store products back as they were before this batch?", [count]);
	}

	function mount(frm) {
		const frappe = globalThis.frappe;
		const may =
			frappe.session.user === "Administrator" || frappe.user.has_role("PIM Manager") || frappe.user.has_role("System Manager");
		if (frm.doc.status === "Done") {
			frm.set_intro(
				frm.doc.action === "Take In As New"
					? translate(
							"These store products were made in the PIM as new draft products, with their items and ERPNext Items. Made by This Batch lists each record. Undo this batch removes them, as long as none is in use or approved."
					  )
					: frm.doc.action === "Confirm Matches"
					? translate(
							"These store products were matched to PIM products, and the store's number for each was kept in the PIM. Undo this batch puts them back as they were."
					  )
					: translate("These store products were left for later. Undo this batch puts them back as waiting."),
				"blue"
			);
			if (may) {
				frm.add_custom_button(translate("Undo this batch"), () =>
					frappe.confirm(undoQuestion(frm.doc.item_count), () =>
						frappe.call({
							method: UNDO,
							args: { batch: frm.doc.name },
							freeze: true,
							callback: () => frm.reload_doc(),
						})
					)
				);
			}
		} else {
			frm.set_intro(translate("This batch was undone."), "gray");
		}
	}

	// Frappe's words for `text`, with {0}, {1} ... filled from `args` in order.
	function translate(text, args) {
		const words = typeof globalThis.__ === "function" ? globalThis.__(text) : text;
		return String(words).replace(/\{(\d+)\}/g, (whole, index) => (args && index in args ? String(args[index]) : whole));
	}

	return { UNDO: UNDO, undoQuestion: undoQuestion, mount: mount };
});
