// Copyright (c) 2026, CETECH Ghana
// License: MIT. See license.txt

// One line of The Map. A store category that gives its products no PIM family keeps them out of
// the PIM: Take in as imported holds them back, and lists them, until a PIM Manager chooses a
// family here. This page says so and leads to those products. `describe` decides the line at the
// top and touches no screen. When several store categories are mapped to one PIM category, its
// products are sent to one of them; Where Products Are Sent says which, and a PIM Manager may
// choose this one instead with Send products here (`may_send_here`).
(function (root, factory) {
	const api = factory();
	if (typeof module === "object" && module.exports) {
		module.exports = api;
	}
	root.cetechBridgeMapLine = api;
	if (root.frappe && root.frappe.ui && root.frappe.ui.form) {
		root.frappe.ui.form.on("Bridge Map Line", {
			refresh(frm) {
				api.mount(frm);
			},
		});
	}
})(typeof globalThis !== "undefined" ? globalThis : this, function () {
	const SEND_HERE = "cetech_commerce_bridge.commerce_bridge.doctype.bridge_map_line.bridge_map_line.send_products_here";
	const TEXT = {
		suggested:
			"This is a suggestion. Products in this category are taken into the PIM only once a person confirms it: choose the PIM family (and category) and save, or use Confirm suggestions in the list.",
		no_family:
			"This line has a PIM category but no PIM family. A product gets its family from one of its categories, so a product with no other category mapped to a family is held back. Choose the PIM family here and save; the next run of Take in as imported then takes it in.",
		not_mapped:
			"Products in this category are taken into the PIM only once it is mapped to a PIM family. Choose the PIM family (and category) and save.",
		send_here_question:
			"From now on, products in this line's PIM category are sent to this store category, in place of the one they are sent to now. Nothing is changed at the store now. Go on?",
	};

	function describe(doc) {
		if (doc.kind !== "Category") {
			return null;
		}
		if (doc.state === "Mapped" && doc.pim_family) {
			return null;
		}
		if (doc.state === "Suggested") {
			return TEXT.suggested;
		}
		if (doc.state === "Mapped") {
			return TEXT.no_family;
		}
		return TEXT.not_mapped;
	}

	// Send products here: for a PIM Manager, on a store category mapped to a PIM category whose
	// products are sent to another store category.
	function may_send_here(doc, canAct) {
		return Boolean(
			canAct && doc.kind === "Category" && doc.state === "Mapped" && doc.pim_category && !doc.sent_here
		);
	}

	function canAct(frappe) {
		return (
			frappe.session.user === "Administrator" ||
			frappe.user.has_role("PIM Manager") ||
			frappe.user.has_role("System Manager")
		);
	}

	// What "Products held back for this line" opens: the products it keeps out of the PIM now.
	function held_back_filters(doc) {
		return { map_line: doc.name, held_back: 1, state: "Open" };
	}

	function mount(frm) {
		if (frm.is_new() || frm.doc.kind !== "Category") {
			return;
		}
		const frappe = globalThis.frappe;
		const text = describe(frm.doc);
		if (text) {
			frm.set_intro(translate(text), "orange");
		} else if (frm.doc.sending_note && !frm.doc.sent_here) {
			// Written by the server, with the store's names already made safe to show.
			frm.set_intro(frm.doc.sending_note, "blue");
		}
		if (may_send_here(frm.doc, canAct(frappe)) && !frm.is_dirty()) {
			frm.add_custom_button(translate("Send products here"), () =>
				frappe.confirm(translate(TEXT.send_here_question), () =>
					frappe.call({
						method: SEND_HERE,
						args: { line: frm.doc.name },
						freeze: true,
						callback(r) {
							frappe.show_alert({ message: r.message, indicator: "green" });
							frm.reload_doc();
						},
					})
				)
			);
		}
		frm.add_custom_button(translate("Products held back for this line"), () =>
			globalThis.frappe.set_route("List", "Bridge Intake Exception", held_back_filters(frm.doc))
		);
	}

	function translate(text) {
		if (typeof globalThis.__ === "function") {
			return globalThis.__(text);
		}
		return text;
	}

	return {
		SEND_HERE: SEND_HERE,
		TEXT: TEXT,
		describe: describe,
		held_back_filters: held_back_filters,
		may_send_here: may_send_here,
		mount: mount,
	};
});
