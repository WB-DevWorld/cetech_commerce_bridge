// Copyright (c) 2026, CETECH Ghana
// License: MIT. See license.txt

// The page of one store order: a line that says where it stands, and the buttons a Sales Manager
// presses: The payment is right, once a payment is checked; Dealt With by Hand, once an order that
// waits for a person has been dealt with. `describe` decides both and touches no screen.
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
	const DEAL_WITH = "cetech_commerce_bridge.woocommerce.orders.deal_with";
	const MAKE = "cetech_commerce_bridge.woocommerce.orders.make_sales_orders";

	const TEXT = {
		Waiting:
			"No draft Sales Order yet. Once the store has been paid, press Make its draft Sales Order here, or Make draft Sales Orders on the Store Connection.",
		Made: "A draft Sales Order exists, with the store's total. A person checks it and submits it.",
		"Needs a Person": "This order waits for a person. What Needs a Person says why.",
		"Dealt With by Hand": "A person has dealt with this order. What Was Done says how. Nothing more is made from it.",
		"Not for ERPNext": "Cancelled, refunded or deleted at the store before anything was made. Nothing needs doing.",
	};

	const DEAL_WITH_TEXT =
		"Once you have done what it needs, by hand in ERPNext or at the store, press Dealt With by Hand and say what you did.";

	const MAKE_TEXT =
		"Once what it waited for is put right, press Make its draft Sales Order. If it needs something done by hand instead, do it in ERPNext or at the store, then press Dealt With by Hand and say what you did.";

	const COLOUR = {
		Waiting: "blue",
		Made: "green",
		"Needs a Person": "orange",
		"Dealt With by Hand": "gray",
		"Not for ERPNext": "gray",
	};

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
		// A draft can be made, or made again, from this page: no draft yet and no payment to check.
		const mayMake =
			!doc.sales_order &&
			!doc.payment_problem &&
			(doc.intake_state === "Waiting" || doc.intake_state === "Needs a Person");
		if (doc.intake_state === "Needs a Person") {
			text = text + " " + (mayMake ? MAKE_TEXT : DEAL_WITH_TEXT);
		}
		if (maySell && mayMake) {
			buttons.push("make");
		}
		if (maySell && doc.intake_state === "Needs a Person") {
			buttons.push("deal_with");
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
		if (view.buttons.includes("accept_payment")) {
			ask(frm, ACCEPT, "The payment is right", "What did you check?");
		}
		if (view.buttons.includes("make")) {
			frm.add_custom_button(translate("Make its draft Sales Order"), function () {
				frappe.call({
					method: MAKE,
					args: { names: [frm.doc.name] },
					freeze: true,
					callback: function () {
						frm.reload_doc();
					},
				});
			});
		}
		if (view.buttons.includes("deal_with")) {
			ask(frm, DEAL_WITH, "Dealt With by Hand", "What did you do?");
		}
	}

	// One button that asks for a few words, then calls the store app and reloads the page.
	function ask(frm, method, title, question) {
		frm.add_custom_button(translate(title), function () {
			frappe.prompt(
				[
					{
						fieldname: "note",
						fieldtype: "Small Text",
						label: translate(question),
						reqd: 1,
					},
				],
				function (values) {
					frappe.call({
						method: method,
						args: { name: frm.doc.name, note: values.note },
						callback: function () {
							frm.reload_doc();
						},
					});
				},
				translate(title)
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
		DEAL_WITH: DEAL_WITH,
		MAKE: MAKE,
		TEXT: TEXT,
		COLOUR: COLOUR,
		describe: describe,
		mount: mount,
	};
});
