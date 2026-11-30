// Copyright (c) 2026, CETECH Ghana
// License: MIT. See license.txt

// One thing Take in as imported could not read into the PIM: what the store wrote, why it is
// listed, and Dealt with for a PIM Manager once it is put right. `describe` decides the line at
// the top and touches no screen.
(function (root, factory) {
	const api = factory();
	if (typeof module === "object" && module.exports) {
		module.exports = api;
	}
	root.cetechBridgeIntakeException = api;
	if (root.frappe && root.frappe.ui && root.frappe.ui.form) {
		root.frappe.ui.form.on("Bridge Intake Exception", {
			refresh(frm) {
				api.mount(frm);
			},
		});
	}
})(typeof globalThis !== "undefined" ? globalThis : this, function () {
	const DEALT_WITH = "cetech_commerce_bridge.woocommerce.take_in_imported.mark_dealt_with";

	const TEXT = {
		dealt_with: "This was dealt with. What Was Done says how.",
		held_back:
			"This store product was not taken into the PIM. Why It Is Listed says what to put right; the next run of Take in as imported then takes it in.",
		changed:
			"The store changed this product after it was taken in. Nothing in the PIM was changed. Why It Is Listed says what changed and what to do.",
		kept: "The store product was taken into the PIM, and this part of it was kept as the store wrote it. Why It Is Listed says what to do on the PIM product.",
	};

	function describe(doc) {
		if (doc.state === "Dealt With") {
			return { text: TEXT.dealt_with, colour: "green" };
		}
		if (Number(doc.held_back)) {
			return { text: TEXT.held_back, colour: "orange" };
		}
		if (doc.what_kind === "Changed at the Store") {
			return { text: TEXT.changed, colour: "blue" };
		}
		return { text: TEXT.kept, colour: "blue" };
	}

	function mount(frm) {
		const frappe = globalThis.frappe;
		const view = describe(frm.doc);
		frm.set_intro(translate(view.text), view.colour);
		const may =
			frappe.session.user === "Administrator" || frappe.user.has_role("PIM Manager") || frappe.user.has_role("System Manager");
		if (frm.doc.state === "Dealt With" || !may) {
			return;
		}
		frm.add_custom_button(translate("Dealt with"), () =>
			frappe.prompt(
				{ fieldname: "note", fieldtype: "Small Text", label: translate("What was done"), reqd: 1 },
				(values) =>
					frappe.call({
						method: DEALT_WITH,
						args: { names: [frm.doc.name], note: values.note },
						freeze: true,
						callback: () => frm.reload_doc(),
					}),
				translate("Dealt with"),
				translate("Mark as dealt with")
			)
		);
	}

	function translate(text) {
		if (typeof globalThis.__ === "function") {
			return globalThis.__(text);
		}
		return text;
	}

	return { DEALT_WITH: DEALT_WITH, TEXT: TEXT, describe: describe, mount: mount };
});
