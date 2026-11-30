// Copyright (c) 2026, CETECH Ghana
// License: MIT. See license.txt

// The page of one store order: a line that says where it stands, and the buttons a Sales Manager
// presses: The payment is right, once a payment is checked; Dealt With by Hand, once an order that
// waits for a person has been dealt with; Make its draft Delivery Note, once the store's connection
// keeps the Delivery Engine's details. `describe` decides them and touches no screen. The line names
// only the buttons its reader has: anyone else is told who does it (the staff guide's walk, 30 Nov).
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
	const DELIVERY_NOTE = "cetech_commerce_bridge.woocommerce.delivery.make_delivery_note";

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

	const DELIVERY_NOTE_TEXT =
		"Once its Sales Order is submitted, press Make its draft Delivery Note: it makes the Delivery Note with the delivery details in its Instructions. A person checks it and submits it.";

	// A Made order whose Sales Order a person has submitted, or cancelled, since it was made.
	const SUBMITTED_TEXT = "Its Sales Order is submitted, with the store's total.";
	const SUBMITTED_DELIVERY_NOTE_TEXT =
		"Press Make its draft Delivery Note to make the Delivery Note with the delivery details in its Instructions. A person checks it and submits it.";
	const CANCELLED_TEXT =
		"Its Sales Order was cancelled in ERPNext. If the order is still a sale, make its Sales Order by hand.";

	// States in which a store order's Sales Order is the one to deliver.
	const DELIVERABLE = ["Made", "Dealt With by Hand"];

	const PAYMENT_TEXT =
		"Check the payment in Paystack. When it is right, press The payment is right and say what you checked; the next Make draft Sales Orders goes on with this order.";

	// The same lines for a Sales Manager, who may not open the Store Connection.
	const WAITING_SELLER_TEXT = "No draft Sales Order yet. Once the store has been paid, press Make its draft Sales Order.";
	const PAYMENT_SELLER_TEXT =
		"Check the payment in Paystack. When it is right, press The payment is right and say what you checked.";
	const THEN_MAKE_TEXT = "Then press Make its draft Sales Order.";

	// The same lines for someone who has none of the buttons (a Sales User, a PIM Manager).
	const READER_TEXT = {
		Waiting: "No draft Sales Order yet. Once the store has been paid, a Sales Manager makes its draft Sales Order.",
		"Needs a Person": "A Sales Manager puts it right, or deals with it by hand.",
		payment: "A Sales Manager checks its payment in Paystack.",
		delivery_note: "Once its Sales Order is submitted, a Sales Manager makes its draft Delivery Note, with the delivery details in its Instructions.",
		submitted_delivery_note: "A Sales Manager makes its draft Delivery Note, with the delivery details in its Instructions.",
	};

	// `may` says what the reader may do: { sell: the order's buttons, connection: the Store
	// Connection's }. `true` or `false` alone means both or neither.
	function describe(doc, may) {
		const reader = typeof may === "object" && may ? may : { sell: Boolean(may), connection: Boolean(may) };
		const maySell = Boolean(reader.sell);
		const seller = maySell ? (reader.connection ? "connection" : "order") : "reader";
		// 0 draft, 1 submitted, 2 cancelled: sent with the page (`onload` on the server).
		const salesOrderState = doc.sales_order && doc.__onload ? doc.__onload.sales_order_docstatus : 0;
		let text = TEXT[doc.intake_state] || "";
		if (doc.intake_state === "Waiting" && seller !== "connection") {
			text = seller === "order" ? WAITING_SELLER_TEXT : READER_TEXT.Waiting;
		}
		if (doc.intake_state === "Made" && salesOrderState === 1) {
			text = SUBMITTED_TEXT;
		} else if (doc.intake_state === "Made" && salesOrderState === 2) {
			text = CANCELLED_TEXT;
		}
		const buttons = [];
		if (doc.payment_problem) {
			text = text + " " + { connection: PAYMENT_TEXT, order: PAYMENT_SELLER_TEXT, reader: READER_TEXT.payment }[seller];
			if (seller === "order" && !doc.sales_order) {
				text = text + " " + THEN_MAKE_TEXT;
			}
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
			text = text + " " + (!maySell ? READER_TEXT["Needs a Person"] : mayMake ? MAKE_TEXT : DEAL_WITH_TEXT);
		}
		if (maySell && mayMake) {
			buttons.push("make");
		}
		if (maySell && doc.intake_state === "Needs a Person") {
			buttons.push("deal_with");
		}
		// Only where the connection keeps the Delivery Engine's details: the order then has a record line.
		if (doc.sales_order && doc.de_record && DELIVERABLE.includes(doc.intake_state)) {
			// Said only on a Made order: a dealt-with one says that nothing more is made from it.
			if (!doc.delivery_note && doc.intake_state === "Made" && salesOrderState !== 2) {
				const submitted = salesOrderState === 1;
				text =
					text +
					" " +
					(maySell
						? submitted
							? SUBMITTED_DELIVERY_NOTE_TEXT
							: DELIVERY_NOTE_TEXT
						: submitted
						? READER_TEXT.submitted_delivery_note
						: READER_TEXT.delivery_note);
			}
			if (maySell) {
				buttons.push("delivery_note");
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

	// Only a System Manager may open a Store Connection: it holds the store's key.
	function mayOpenConnection() {
		return frappe.session.user === "Administrator" || frappe.user.has_role("System Manager");
	}

	function mount(frm) {
		const view = describe(frm.doc, { sell: maySell(), connection: mayOpenConnection() });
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
		if (view.buttons.includes("delivery_note")) {
			frm.add_custom_button(translate("Make its draft Delivery Note"), function () {
				frappe.call({
					method: DELIVERY_NOTE,
					args: { name: frm.doc.name },
					freeze: true,
					callback: function (r) {
						const note = r.message || {};
						if (!note.name) {
							return;
						}
						frappe.show_alert({ message: deliveryNoteMessage(note), indicator: "green" });
						frappe.set_route("Form", "Delivery Note", note.name);
					},
				});
			});
		}
	}

	// What the person is told once the Delivery Note is there.
	function deliveryNoteMessage(note) {
		const text = note.made
			? "Draft Delivery Note {0} made. Check it and submit it."
			: "A draft Delivery Note {0} was already made for this order. Check it and submit it.";
		return translate(text).replace("{0}", note.name);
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

	// Frappe's words for `text`, with {0}, {1} ... filled from `args` in order.
	function translate(text, args) {
		const words = typeof globalThis.__ === "function" ? globalThis.__(text) : text;
		return String(words).replace(/\{(\d+)\}/g, (whole, index) => (args && index in args ? String(args[index]) : whole));
	}

	return {
		ACCEPT: ACCEPT,
		DEAL_WITH: DEAL_WITH,
		MAKE: MAKE,
		DELIVERY_NOTE: DELIVERY_NOTE,
		deliveryNoteMessage: deliveryNoteMessage,
		TEXT: TEXT,
		READER_TEXT: READER_TEXT,
		COLOUR: COLOUR,
		describe: describe,
		mount: mount,
	};
});
