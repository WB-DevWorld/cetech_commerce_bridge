// Copyright (c) 2026, CETECH Ghana
// License: MIT. See license.txt

// The page of one store order: a line that says where it stands, and the buttons a Sales Manager
// presses: The payment is right, once a payment is checked; Dealt With by Hand, once an order that
// waits for a person has been dealt with; Make its draft Delivery Note, once the store's connection
// keeps the Delivery Engine's details. `describe` decides them and touches no screen. The line names
// only the buttons its reader has: anyone else is told who does it (the staff guide's walk, 30 Nov).
// Make its draft Delivery Note goes only to a login that may make Delivery Notes in ERPNext, which
// the server says with the page (the review of 0.13.1: a Sales Manager alone was told to press it).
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
	const ASK_PAYSTACK = "cetech_commerce_bridge.paystack.check.check_order";
	const DELIVERY_NOTE = "cetech_commerce_bridge.woocommerce.delivery.make_delivery_note";
	const READY_TO_COLLECT = "cetech_commerce_bridge.collection.ready_to_collect";
	const NOT_READY_AFTER_ALL = "cetech_commerce_bridge.collection.not_ready_after_all";
	const READY_QUESTION =
		"Is this order packed and set aside for the customer? Where the shop is told, it may tell the customer that the order is ready.";
	const NOT_READY_QUESTION =
		"Is this order not ready to collect after all? It then waits to be made ready again. A shop that was already told cannot be untold: you are then told what to do.";

	const TEXT = {
		Waiting:
			"No draft Sales Order yet. Once the order is paid, or taken as cash on delivery, press Make its draft Sales Order here, or Make draft Sales Orders on the Store Connection.",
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
	// The same for a Sales Manager or System Manager whose login may not make Delivery Notes.
	const DELIVERY_NOTE_ASK_TEXT =
		"Once its Sales Order is submitted, ask someone with the Sales User or Stock User role to make its Delivery Note: your login may not make Delivery Notes in ERPNext.";

	// A Made order whose Sales Order a person has submitted, or cancelled, since it was made.
	const SUBMITTED_TEXT = "Its Sales Order is submitted, with the store's total.";
	const SUBMITTED_DELIVERY_NOTE_TEXT =
		"Press Make its draft Delivery Note to make the Delivery Note with the delivery details in its Instructions. A person checks it and submits it.";
	const CANCELLED_TEXT =
		"Its Sales Order was cancelled in ERPNext. If the order is still a sale, make its Sales Order by hand.";

	// What comes next once its Sales Order is submitted, for the person who reads it (the re-run of
	// 4 Dec 2026: D.17 told a Sales User nothing; D.25 still offered a Delivery Note when all was delivered).
	const NEXT = {
		delivered: "All of it is delivered. Nothing more needs doing here.",
		draft_note:
			"Its draft Delivery Note is made, with the delivery details in its Instructions box (under More Info, Additional Info). Open it from Delivery Note below, check it and submit it.",
		draft_note_other:
			"Its draft Delivery Note is made. Someone with ERPNext's Sales User or Stock User role checks it and submits it.",
		part: "Part of it is delivered.",
		rest: "Press Make its draft Delivery Note for the rest.",
		rest_other:
			"A Sales Manager whose login also has the Sales User or Stock User role makes a draft Delivery Note for the rest here.",
		usual: "Make its Delivery Note from the Sales Order, as usual: on the Sales Order, Create, Delivery Note.",
		usual_other:
			"Someone with ERPNext's Sales User or Stock User role makes its Delivery Note from the Sales Order, as usual.",
		on_hold: "It is on hold: when it may go ahead, open the Sales Order and choose Status, Resume.",
		on_hold_other:
			"It is on hold: when it may go ahead, someone with the Sales User or Sales Manager role resumes it (on the Sales Order, Status, Resume).",
		closed: "It is closed: if something is still to be delivered, open the Sales Order and choose Status, Re-open.",
		closed_other:
			"It is closed: if something is still to be delivered, someone with the Sales User or Sales Manager role re-opens it (on the Sales Order, Status, Re-open).",
		then_press: "Then press Make its draft Delivery Note.",
		// For a Sales Manager or System Manager whose login may not make Delivery Notes.
		ask: "Ask someone with the Sales User or Stock User role to make its Delivery Note: your login may not make Delivery Notes in ERPNext.",
		rest_ask:
			"Ask someone with the Sales User or Stock User role to make a Delivery Note for the rest: your login may not make Delivery Notes in ERPNext.",
		then_ask:
			"Then ask someone with the Sales User or Stock User role to make its Delivery Note: your login may not make Delivery Notes in ERPNext.",
	};

	// An order that waits for a person while its draft Sales Order is kept (the re-run of 4 Dec 2026, M.20).
	const DRAFT_KEPT_TEXT =
		"Its draft Sales Order is kept: check it as What Needs a Person says, then submit it, change it or delete it. Once that is done, press Dealt With by Hand and say what you did.";

	// The help under the Sales Order box, by where the Sales Order stands (0 draft, 1 submitted, 2 cancelled).
	// It says why Ignore Pricing Rule is ticked on it, which ERPNext keeps in a folded section (the
	// re-run of 4 Dec 2026, Q.10).
	const KEPT_PRICES =
		"Its lines keep the prices the store accepted: Ignore Pricing Rule is ticked on it (section Currency and Price List), so ERPNext's Pricing Rules do not change them.";
	const SALES_ORDER_HELP = {
		0: "Made by the store app as a draft. A person checks it and submits it. " + KEPT_PRICES,
		1: "Made by the store app as a draft, and since submitted by a person. " + KEPT_PRICES,
		2: "Made by the store app as a draft, and since cancelled in ERPNext.",
	};

	// States in which a store order's Sales Order is the one to deliver. Dealt With by Hand too: staff
	// mark an order so after putting its Sales Order right themselves, and only this page's button
	// brings the Delivery Engine's details into the Delivery Note's Instructions.
	const DELIVERABLE = ["Made", "Dealt With by Hand"];

	// A dealt-with order whose Sales Order is still there says what comes next, not that nothing more
	// is made from it (the check of 0.13.1 on screen). Its Sales Order may differ from the store's total.
	const DEALT_WITH_HEAD = "A person has dealt with this order. What Was Done says how.";
	const DEALT_WITH_SUBMITTED_TEXT = "Its Sales Order is submitted.";

	const PAYMENT_TEXT =
		"Check the payment in Paystack. When it is right, press The payment is right and say what you checked; the next Make draft Sales Orders goes on with this order.";

	// The same lines for a Sales Manager, who may not open the Store Connection.
	const WAITING_SELLER_TEXT =
		"No draft Sales Order yet. Once the order is paid, or taken as cash on delivery, press Make its draft Sales Order.";
	const WAITS_FOR_MONEY_TEXT =
		"No draft Sales Order yet: the shop is waiting for this order's money. What Needs a Person says what to do.";
	const PAYMENT_SELLER_TEXT =
		"Check the payment in Paystack. When it is right, press The payment is right and say what you checked.";
	const THEN_MAKE_TEXT = "Then press Make its draft Sales Order.";

	// The same lines for someone who has none of the buttons (a Sales User, a PIM Manager). The
	// button needs both rights: the Sales Manager role (or System Manager) for the store order, and
	// ERPNext's Sales User or Stock User role for the Delivery Note; a Sales Manager alone may not
	// make one (the check of 0.13.1 on screen).
	const READER_TEXT = {
		Waiting:
			"No draft Sales Order yet. Once the order is paid, or taken as cash on delivery, a Sales Manager makes its draft Sales Order.",
		"Needs a Person": "A Sales Manager puts it right, or deals with it by hand.",
		payment: "A Sales Manager checks its payment in Paystack.",
		delivery_note:
			"Once its Sales Order is submitted, a Sales Manager whose login also has the Sales User or Stock User role makes its draft Delivery Note here, with the delivery details in its Instructions.",
		submitted_delivery_note:
			"A Sales Manager whose login also has the Sales User or Stock User role makes its draft Delivery Note here, with the delivery details in its Instructions.",
	};

	// `may` says what the reader may do: { sell: the order's buttons, connection: the Store
	// Connection's }. `true` or `false` alone means both or neither.
	function describe(doc, may) {
		const reader = typeof may === "object" && may ? may : { sell: Boolean(may), connection: Boolean(may) };
		const maySell = Boolean(reader.sell);
		const seller = maySell ? (reader.connection ? "connection" : "order") : "reader";
		// 0 draft, 1 submitted, 2 cancelled: sent with the page (`onload` on the server).
		const loaded = doc.__onload || {};
		// Whether this login may make Delivery Notes in ERPNext: sent with the page too.
		const mayNote = maySell && Boolean(loaded.may_make_delivery_note);
		const salesOrderState = doc.sales_order && doc.__onload ? loaded.sales_order_docstatus : 0;
		const delivered = Number(loaded.sales_order_delivered) || 0;
		const allDelivered = salesOrderState === 1 && delivered >= 100;
		let text = TEXT[doc.intake_state] || "";
		if (doc.intake_state === "Waiting" && seller !== "connection") {
			text = seller === "order" ? WAITING_SELLER_TEXT : READER_TEXT.Waiting;
		}
		// Mobile Money or a transfer that nobody at the shop has confirmed: What Needs a Person says what
		// is waited for and who does it. There is nothing to press here until then.
		const waitsForMoney = doc.intake_state === "Waiting" && Boolean(loaded.waits_for_its_money);
		if (waitsForMoney) {
			text = WAITS_FOR_MONEY_TEXT;
		}
		if (doc.intake_state === "Made" && salesOrderState === 1) {
			text = SUBMITTED_TEXT;
		} else if (doc.intake_state === "Made" && salesOrderState === 2) {
			text = CANCELLED_TEXT;
		}
		const buttons = [];
		// An order a person dealt with by hand asks for nothing more, whatever its payment still shows.
		if (doc.payment_problem && doc.intake_state !== "Dealt With by Hand") {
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
			!waitsForMoney &&
			!doc.sales_order &&
			!doc.payment_problem &&
			(doc.intake_state === "Waiting" || doc.intake_state === "Needs a Person");
		if (doc.intake_state === "Needs a Person") {
			const draftKept = doc.sales_order && salesOrderState === 0;
			text =
				text +
				" " +
				(!maySell ? READER_TEXT["Needs a Person"] : mayMake ? MAKE_TEXT : draftKept ? DRAFT_KEPT_TEXT : DEAL_WITH_TEXT);
		}
		if (maySell && loaded.may_ask_paystack) {
			buttons.push("ask_paystack");
		}
		if (maySell && mayMake) {
			buttons.push("make");
		}
		if (maySell && doc.intake_state === "Needs a Person") {
			buttons.push("deal_with");
		}
		// What comes next once there is a Sales Order to deliver. A dealt-with order whose Sales Order is
		// cancelled or gone keeps its line: nothing more is made from it.
		const dealt = doc.intake_state === "Dealt With by Hand";
		const noteLine = mayNote ? DELIVERY_NOTE_TEXT : maySell ? DELIVERY_NOTE_ASK_TEXT : READER_TEXT.delivery_note;
		if (doc.intake_state === "Made" && doc.sales_order && salesOrderState === 1) {
			text = text + " " + afterSubmit(doc, loaded, maySell);
		} else if (doc.intake_state === "Made" && doc.sales_order && salesOrderState === 0 && doc.de_record && !doc.delivery_note) {
			text = text + " " + noteLine;
		} else if (dealt && doc.sales_order && salesOrderState === 1) {
			text = DEALT_WITH_HEAD + " " + DEALT_WITH_SUBMITTED_TEXT + " " + afterSubmit(doc, loaded, maySell);
		} else if (dealt && doc.sales_order && salesOrderState === 0 && doc.de_record && !doc.delivery_note) {
			text = DEALT_WITH_HEAD + " " + noteLine;
		}
		// Only where the connection keeps the Delivery Engine's details: the order then has a record line.
		// Not once all of it is delivered: there is nothing left to make. Not to a login ERPNext would refuse.
		// Only from a Sales Order that is there, as a draft or submitted: not a cancelled one, which
		// cannot be submitted again (order 8105), nor one that is gone.
		const salesOrderThere = salesOrderState === 0 || salesOrderState === 1;
		if (
			mayNote &&
			doc.sales_order &&
			salesOrderThere &&
			doc.de_record &&
			DELIVERABLE.includes(doc.intake_state) &&
			!allDelivered
		) {
			buttons.push("delivery_note");
		}
		return {
			text: text.trim(),
			colour: COLOUR[doc.intake_state] || "gray",
			buttons: buttons,
			salesOrderHelp: doc.sales_order ? SALES_ORDER_HELP[salesOrderState] || SALES_ORDER_HELP[0] : "",
		};
	}

	// What comes next for a Made order whose Sales Order is submitted, in words for this reader.
	function afterSubmit(doc, loaded, maySell) {
		const delivered = Number(loaded.sales_order_delivered) || 0;
		const status = loaded.sales_order_status;
		const mayChange = Boolean(loaded.may_change_sales_order_status);
		const maySubmitNote = Boolean(loaded.may_submit_delivery_note);
		const mayNote = maySell && Boolean(loaded.may_make_delivery_note);
		const pressAfter = maySell && doc.de_record ? " " + (mayNote ? NEXT.then_press : NEXT.then_ask) : "";
		if (delivered >= 100) {
			return NEXT.delivered;
		}
		if (status === "On Hold") {
			return (mayChange ? NEXT.on_hold : NEXT.on_hold_other) + pressAfter;
		}
		if (status === "Closed") {
			return (mayChange ? NEXT.closed : NEXT.closed_other) + pressAfter;
		}
		const part = delivered > 0 ? NEXT.part + " " : "";
		if (!doc.de_record) {
			return part + (maySubmitNote ? NEXT.usual : NEXT.usual_other);
		}
		if (doc.delivery_note && loaded.delivery_note_docstatus === 0) {
			return maySubmitNote ? NEXT.draft_note : NEXT.draft_note_other;
		}
		if (part) {
			return part + (mayNote ? NEXT.rest : maySell ? NEXT.rest_ask : NEXT.rest_other);
		}
		return mayNote ? SUBMITTED_DELIVERY_NOTE_TEXT : maySell ? NEXT.ask : READER_TEXT.submitted_delivery_note;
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

	// A login named on the page (Dealt With By, Decided By) shows by its full name: Frappe's link
	// to a login shows <field>_full_name when the record carries it, and the server sends the names
	// (the re-run of 4 Dec 2026 read sheets.sales@sheets.test). Nothing is saved.
	function showFullNames(frm) {
		const names = (frm.doc.__onload && frm.doc.__onload.full_names) || {};
		Object.keys(names).forEach(function (fieldname) {
			frm.doc[fieldname + "_full_name"] = names[fieldname];
			frm.refresh_field(fieldname);
		});
	}

	// An order the customer collects (collection.py, D79). The server sends where it stands, in words,
	// whether this login may press Ready to Collect now, and whether it may take that back (Not Ready
	// After All). For every other order it sends nothing, and the page is as it was.
	function collection(doc) {
		const found = (doc.__onload && doc.__onload.collection) || null;
		if (!found) {
			return { text: "", offer: false, takeBack: false };
		}
		return { text: found.words || "", offer: Boolean(found.offer), takeBack: Boolean(found.take_back) };
	}

	function mount(frm) {
		showFullNames(frm);
		const view = describe(frm.doc, { sell: maySell(), connection: mayOpenConnection() });
		const collect = collection(frm.doc);
		frm.set_intro([translate(view.text), collect.text].filter(Boolean).join(" "), view.colour);
		if (collect.offer) {
			frm.add_custom_button(translate("Ready to Collect"), function () {
				frappe.confirm(translate(READY_QUESTION), function () {
					frappe.call({
						method: READY_TO_COLLECT,
						args: { name: frm.doc.name },
						freeze: true,
						callback: function (r) {
							const answer = r.message || {};
							if (answer.message) {
								frappe.show_alert({ message: answer.message, indicator: "green" }, 10);
							}
							frm.reload_doc();
						},
					});
				});
			});
		}
		if (collect.takeBack) {
			frm.add_custom_button(translate("Not Ready After All"), function () {
				frappe.confirm(translate(NOT_READY_QUESTION), function () {
					frappe.call({
						method: NOT_READY_AFTER_ALL,
						args: { name: frm.doc.name },
						freeze: true,
						callback: function (r) {
							const answer = r.message || {};
							if (answer.message) {
								frappe.show_alert({ message: answer.message, indicator: "green" }, 10);
							}
							frm.reload_doc();
						},
					});
				});
			});
		}
		if (view.salesOrderHelp && frm.set_df_property) {
			frm.set_df_property("sales_order", "description", translate(view.salesOrderHelp));
		}
		if (view.buttons.includes("accept_payment")) {
			ask(frm, ACCEPT, "The payment is right", "What did you check?");
		}
		if (view.buttons.includes("ask_paystack")) {
			frm.add_custom_button(translate("Check the payment with Paystack"), function () {
				frappe.call({
					method: ASK_PAYSTACK,
					args: { name: frm.doc.name },
					freeze: true,
					callback: function (r) {
						const answer = r.message || {};
						if (answer.note) {
							frappe.show_alert({ message: answer.note, indicator: answer.result === "Agrees" ? "green" : "orange" }, 10);
						}
						frm.reload_doc();
					},
				});
			});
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
		// The details sit in a section ERPNext keeps folded, so the note says where (the re-run of 4 Dec 2026, D.15).
		const text = note.made
			? "Draft Delivery Note {0} made. Check it and submit it. The delivery details are in its Instructions box, under More Info, Additional Info."
			: "A draft Delivery Note {0} was already made for this order. Check it and submit it. The delivery details are in its Instructions box, under More Info, Additional Info.";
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
		ASK_PAYSTACK: ASK_PAYSTACK,
		DELIVERY_NOTE: DELIVERY_NOTE,
		READY_TO_COLLECT: READY_TO_COLLECT,
		NOT_READY_AFTER_ALL: NOT_READY_AFTER_ALL,
		collection: collection,
		deliveryNoteMessage: deliveryNoteMessage,
		TEXT: TEXT,
		READER_TEXT: READER_TEXT,
		NEXT: NEXT,
		DRAFT_KEPT_TEXT: DRAFT_KEPT_TEXT,
		DELIVERY_NOTE_ASK_TEXT: DELIVERY_NOTE_ASK_TEXT,
		SALES_ORDER_HELP: SALES_ORDER_HELP,
		COLOUR: COLOUR,
		describe: describe,
		mount: mount,
		showFullNames: showFullNames,
	};
});
