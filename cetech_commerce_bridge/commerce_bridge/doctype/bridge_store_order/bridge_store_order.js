// Copyright (c) 2026, CETECH Ghana
// License: MIT. See license.txt

// The page of one store order: a line that says where it stands, and, when its payment needs
// checking, the button a Sales Manager presses once it is checked. `describe` decides both and
// touches no screen.
(function (root, factory) {
	const api = factory();
	if (typeof module === "object" && module.exports) {
		module.exports = api;
	}
	root.cetechBridgeStoreOrder = api;
	if (root.frappe && root.frappe.ui && root.frappe.ui.form) {
		root.frappe.ui.form.on("Bridge Store Order", {
			refresh(frm) {
				api.mount(frm);
			},
		});
	}
})(typeof globalThis !== "undefined" ? globalThis : this, function () {
	const ACCEPT = "cetech_commerce_bridge.woocommerce.orders.accept_payment";

	const TEXT = {
		Waiting: "No draft Sales Order yet. Once the store has been paid, press Make draft Sales Orders on the Store Connection.",
		Made: "A draft Sales Order exists, with the store's total. A person checks it and submits it.",
		"Needs a Person": "This order waits for a person. What Needs a Person says why.",
		"Not for ERPNext": "Cancelled, refunded or deleted at the store before anything was made. Nothing needs doing.",
	};

	const COLOUR = { Waiting: "blue", Made: "green", "Needs a Person": "orange", "Not for ERPNext": "gray" };

	const PAYMENT_TEXT =
		"Check the payment in Paystack. When it is right, press The payment is right and say what you checked; the next Make draft Sales Orders goes on with this order.";

	function describe(doc, maySell) {
		let text = TEXT[doc.intake_state] || "";
		const buttons = [];
		if (doc.payment_problem) {
			text = text + " " + PAYMENT_TEXT;
			if (maySell) {
				buttons.push("accept_payment");
			}
		}
		return { text: text.trim(), colour: COLOUR[doc.intake_state] || "gray", buttons: buttons };
	}

	function maySell() {
		return (
			frappe.session.user === "Administrator" ||
			frappe.user.has_role("Sales Manager") ||
			frappe.user.has_role("System Manager")
		);
	}

	function mount(frm) {
		const view = describe(frm.doc, maySell());
		frm.set_intro(translate(view.text), view.colour);
		if (!view.buttons.includes("accept_payment")) {
			return;
		}
		frm.add_custom_button(translate("The payment is right"), function () {
			frappe.prompt(
				[
					{
						fieldname: "note",
						fieldtype: "Small Text",
						label: translate("What did you check?"),
						reqd: 1,
					},
				],
				function (values) {
					frappe.call({
						method: ACCEPT,
						args: { name: frm.doc.name, note: values.note },
						callback: function () {
							frm.reload_doc();
						},
					});
				},
				translate("The payment is right")
			);
		});
	}

	function translate(text) {
		if (typeof globalThis.__ === "function") {
			return globalThis.__(text);
		}
		return text;
	}

	return {
		ACCEPT: ACCEPT,
		TEXT: TEXT,
		COLOUR: COLOUR,
		describe: describe,
		mount: mount,
	};
});
