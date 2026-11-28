// Copyright (c) 2026, CETECH Ghana
// License: MIT. See license.txt

// One line of The Map. A store category that is not mapped to a PIM family by a person keeps its
// products out of the PIM: Take in as imported holds them back, and lists them, until the line
// is confirmed here. This page says so and leads to those products.
frappe.ui.form.on("Bridge Map Line", {
	refresh(frm) {
		if (frm.is_new() || frm.doc.kind !== "Category") {
			return;
		}
		if (frm.doc.state !== "Mapped" || !frm.doc.pim_family) {
			frm.set_intro(
				frm.doc.state === "Suggested"
					? __("This is a suggestion. Products in this category are taken into the PIM only once a person confirms it: choose the PIM family (and category) and save, or use Confirm suggestions in the list.")
					: __("Products in this category are taken into the PIM only once it is mapped to a PIM family. Choose the PIM family (and category) and save."),
				"orange"
			);
		}
		frm.add_custom_button(__("Products held back for this line"), () =>
			frappe.set_route("List", "Bridge Intake Exception", { map_line: frm.doc.name, state: "Open" })
		);
	},
});
