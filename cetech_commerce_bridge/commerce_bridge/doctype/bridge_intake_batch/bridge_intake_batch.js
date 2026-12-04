// Copyright (c) 2026, CETECH Ghana
// License: MIT. See license.txt

// One intake batch: what it did, Undo this batch for a PIM Manager, and once undone, by whom,
// when and what the undo removed and kept. `describe`, `labels` and `undoQuestion` decide the
// words and touch no screen.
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
	const IMPORTED = "Take In As Imported";

	// The walk of 30 Nov 2026 saw "Put these 1 store products back ...". The review of 4 Dec 2026:
	// for a batch of Take in as imported, the question says that changes made by hand are lost.
	function undoQuestion(count, action) {
		if (action === IMPORTED) {
			if (Number(count) === 1) {
				return translate(
					"Remove the draft product this batch took in, and put its store product back as waiting? Changes made by hand to it since are lost."
				);
			}
			return translate(
				"Remove the {0} draft products this batch took in, and put their store products back as waiting? Changes made by hand to these draft products since are lost.",
				[count]
			);
		}
		if (Number(count) === 1) {
			return translate("Put this store product back as it was before this batch?");
		}
		return translate("Put these {0} store products back as they were before this batch?", [count]);
	}

	const TEXT = {
		"Take In As Imported":
			"These store products were taken into the PIM as imported draft products by a run of Take in as imported, with their text, pictures and items. Made by This Batch, on each product's line, says what was made. Undo this batch removes them and what was listed about them, as long as none has been sent for review and nobody has added anything to them since. An ERPNext Item that already existed is never removed.",
		"Take In As New":
			"These store products were made in the PIM as new draft products, with their items and ERPNext Items. Made by This Batch, on each product's line, says what was made. Undo this batch removes them, as long as none is in use or approved.",
		"Confirm Matches":
			"These store products were matched to PIM products, and the store's number for each was kept in the PIM. Undo this batch puts them back as they were.",
		"Leave For Later": "These store products were left for later. Undo this batch puts them back as waiting.",
	};

	// A batch of Take in as imported was approved by nobody: it is the run a PIM Manager started.
	function labels(doc) {
		return doc.action === IMPORTED
			? { approved_by: "Taken In By", approved_on: "Taken In On" }
			: { approved_by: "Approved By", approved_on: "Approved On" };
	}

	// `who` and `when` are the undoer's name and the time as the screen writes them.
	function describe(doc, who, when) {
		if (doc.status === "Undone") {
			const done = translate("This batch was undone by {0} on {1}.", [who, when]);
			if (doc.undo_note) {
				return { text: done.replace(/\.$/, ": ") + doc.undo_note, colour: "gray", undo: false };
			}
			return { text: done, colour: "gray", undo: false };
		}
		if (doc.undo_note) {
			// While it is being undone in the background, or why the undo did not go through.
			return { text: doc.undo_note, colour: "orange", undo: true };
		}
		return { text: translate(TEXT[doc.action] || TEXT["Leave For Later"]), colour: "blue", undo: true };
	}

	function mount(frm) {
		const frappe = globalThis.frappe;
		const names = labels(frm.doc);
		for (const field of Object.keys(names)) {
			frm.set_df_property(field, "label", translate(names[field]));
		}
		// The person's name, also for the person looking (frappe.user.full_name says "You" then).
		const who = frm.doc.undone_by ? frappe.user_info(frm.doc.undone_by).fullname || frm.doc.undone_by : "";
		const when = frm.doc.undone_on ? frappe.datetime.str_to_user(frm.doc.undone_on) : "";
		const view = describe(frm.doc, who, when);
		frm.set_intro(view.text, view.colour);
		const may =
			frappe.session.user === "Administrator" || frappe.user.has_role("PIM Manager") || frappe.user.has_role("System Manager");
		if (!view.undo || !may || frm.doc.status !== "Done") {
			return;
		}
		frm.add_custom_button(translate("Undo this batch"), () =>
			frappe.confirm(undoQuestion(frm.doc.item_count, frm.doc.action), () =>
				frappe.call({
					method: UNDO,
					args: { batch: frm.doc.name },
					freeze: true,
					callback(r) {
						if (r.message === "Started") {
							frappe.show_alert({
								message: translate("Being undone in the background. Load the page again in a few minutes."),
								indicator: "blue",
							});
						}
						frm.reload_doc();
					},
				})
			)
		);
	}

	// Frappe's words for `text`, with {0}, {1} ... filled from `args` in order.
	function translate(text, args) {
		const words = typeof globalThis.__ === "function" ? globalThis.__(text) : text;
		return String(words).replace(/\{(\d+)\}/g, (whole, index) => (args && index in args ? String(args[index]) : whole));
	}

	return { UNDO: UNDO, TEXT: TEXT, labels: labels, describe: describe, undoQuestion: undoQuestion, mount: mount };
});
