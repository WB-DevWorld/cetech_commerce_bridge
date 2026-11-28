// Copyright (c) 2026, CETECH Ghana
// License: MIT. See license.txt

// One thing Take in as imported could not read into the PIM: what the store wrote, why it is
// listed, and Dealt with for a PIM Manager once it is put right.
frappe.ui.form.on("Bridge Intake Exception", {
	refresh(frm) {
		const may =
			frappe.session.user === "Administrator" || frappe.user.has_role("PIM Manager") || frappe.user.has_role("System Manager");
		if (frm.doc.state === "Dealt With") {
			frm.set_intro(__("This was dealt with. What Was Done says how."), "green");
			return;
		}
		frm.set_intro(
			cint(frm.doc.held_back)
				? __("This store product was not taken into the PIM. Why It Is Listed says what to put right; the next run of Take in as imported then takes it in.")
				: __("The store product was taken into the PIM, and this part of it was kept as the store wrote it. Why It Is Listed says what to do on the PIM product."),
			cint(frm.doc.held_back) ? "orange" : "blue"
		);
		if (may) {
			frm.add_custom_button(__("Dealt with"), () =>
				frappe.prompt(
					{ fieldname: "note", fieldtype: "Small Text", label: __("What was done"), reqd: 1 },
					(values) =>
						frappe.call({
							method: "cetech_commerce_bridge.woocommerce.take_in_imported.mark_dealt_with",
							args: { names: [frm.doc.name], note: values.note },
							freeze: true,
							callback: () => frm.reload_doc(),
						}),
					__("Dealt with"),
					__("Mark as dealt with")
				)
			);
		}
	},
});
