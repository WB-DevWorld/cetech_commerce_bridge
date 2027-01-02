// Copyright (c) 2026, CETECH Ghana
// License: MIT. See license.txt

// The page of one outgoing change: a line that says where it stands and what, if anything,
// a PIM Manager has to do, and the buttons for that. `describe` decides both and touches no
// screen, so it can be tested without a browser.
(function (root, factory) {
	const api = factory();
	if (typeof module === "object" && module.exports) {
		module.exports = api;
	}
	root.cetechBridgeOutgoingChange = api;
	if (root.frappe && root.frappe.ui && root.frappe.ui.form) {
		root.frappe.ui.form.on("Bridge Outgoing Change", {
			setup() {
				api.mountKinds(root.frappe);
			},
			refresh(frm) {
				api.mount(frm);
			},
		});
	}
})(typeof globalThis !== "undefined" ? globalThis : this, function () {
	const METHODS = {
		try_again: "cetech_commerce_bridge.sending.outbox.try_again",
		cancel: "cetech_commerce_bridge.sending.outbox.cancel_change",
		confirm: "cetech_commerce_bridge.sending.outbox.confirm_arrival",
		settle_reference: "cetech_commerce_bridge.sending.store_ids.settle_reference",
	};

	// Shown in place of the usual line on a change that reached the store but whose reference
	// there does not agree with what the PIM holds. The Reference Problem box says which two.
	const REFERENCE_PROBLEM =
		"This change reached the store, but the store's reference for it does not agree with what the PIM holds. Read Reference Problem. Find out which reference is right, correct the External Entity Mapping in the PIM if it is the wrong one, then use Reference checked.";

	const HELD = {
		"No Sender Installed":
			"Nothing is sent to this kind of store yet: the part of the store app that does the sending is not installed. This change waits here until it is. Nothing is needed from you.",
		"Store Switched Off":
			"This store, or the system it belongs to, is switched off. The change waits until a PIM Manager ticks Enabled on the store's External Instance and on its External System.",
		"Store Not Live":
			"Sending to this store is not switched on. The change waits until a PIM Manager sets Outbound Mode to Live on the store's External Instance.",
		"An Earlier Change Is Not Finished":
			"An earlier change to the same thing has not finished, and this one goes out after it. Find the earlier one in the list: it may be waiting for a decision.",
		"Its Main Record Is Not at the Store Yet":
			"It needs another record at the store first: the main product of a choice, or the category above a category. It waits until that one is at the store, and goes out after it.",
		"No Connection to This Store":
			"The store app has no connection to this store. The change waits until a System Manager adds the store's Store Connection, with its key.",
		"Sending Not Allowed for This Store":
			"Sending to this store is not allowed yet. The change waits until a System Manager enters a key made for Read and Write on the store's Store Connection and ticks Sending to This Store Is Allowed.",
		"No Delivery Set-up for This Shop Yet":
			"This shop does not have this product yet, and it holds new products until its delivery is set up. The change waits until a PIM Manager has checked a delivery set-up for the country the shop sells in: open the shop's Store Connection and look under Delivery Set-ups. It then goes by itself.",
		"No Pick-up Choice at This Shop Yet":
			"This shop does not have this product yet, and the product's delivery wish says customers collect it. The change waits until a checked delivery set-up of the shop has a pick-up choice, or the wish is changed. It then goes by itself.",
	};

	const TEXT = {
		Waiting: "This change is waiting its turn. It usually goes out within a few minutes. When many changes wait, stops and stock figures go first, so it can take longer.",
		Sending: "This change is being sent at this moment. Load the page again in a minute.",
		Sent: "This change reached the store. Nothing more is needed.",
		"Will Retry":
			"The last attempt failed. The next one is made after the time under Next Attempt After. To try sooner, use Try again now.",
		"Needs Attention":
			"This change has stopped: it failed as often as it is allowed to, or the store refused it. Read Last Error. When the cause is put right, use Try again now. If the change is no longer wanted, use Cancel this change.",
		"Not Confirmed":
			"This change was sent, but the store's answer did not come back, so it is not known whether the store has it. Look at the store first. Then use It arrived, or It did not arrive, which sends it again.",
		Replaced:
			"A newer change to the same thing took the place of this one. It was not sent, and nothing is needed.",
		Cancelled:
			"A PIM Manager or a System Manager cancelled this change, so it was not sent. Decided By and the Note say who and why.",
	};

	// A change the store app took back itself, before it went: no person decided it, so Decided By
	// is empty (the re-run of 4 Dec 2026, D.29, W.18, W.19).
	const TAKEN_BACK =
		"The store app took this change back before it went to the store, so it was not sent. The Note under Decision says why. Nothing is needed from you.";

	// Closed without a word to the store. The box Nothing Was Sent holds the reason (the walk of 27 Dec
	// 2026: the page said that the change had reached the store).
	const NOTHING_TOLD =
		"Nothing was sent to the store, because there was nothing to tell it. Nothing Was Sent, below, says why. Nothing is needed from you.";

	// A stock figure kept back because the shop has fewer than its orders explain, or an order holds the
	// product that ERPNext does not count for it (woocommerce/stock_first_look.py).
	const FEWER_AT_STORE =
		"This stock figure was kept back, so that nothing sold comes back on sale: the shop has fewer pieces than ERPNext knows of. Last Error says how many. Is an order named there? Put that order right first. Otherwise somebody sold at the shop's own till, or typed a number at the shop: count the goods. Are pieces gone? Put the stock right in ERPNext, and the right figure goes by itself. Is ERPNext right? Press Try again now.";

	// Kind of Change in words. The sending code (order.status.save) only identifies; staff read the
	// words (the re-run of 4 Dec 2026, D.29). A code not known here is shown as it is.
	const KIND = {
		"catalogue.product.save": "Product",
		"catalogue.product.stop": "Off sale",
		"catalogue.product.publish": "On sale for the first time",
		"catalogue.variation.save": "Choice of a product",
		"catalogue.category.create": "New category",
		"catalogue.category.save": "Category",
		"stock.level.save": "Stock figure",
		"price.regular.save": "Price",
		"price.sale.save": "Sale price",
		"price.group.save": "Group price",
		"price.tiers.save": "Quantity prices",
		"price.currencies.save": "Prices in each currency",
		"order.status.save": "Order status",
		"order.fulfillment.create": "Delivery of an order",
		"tax.lines.save": "Tax lines",
		"exchange.rate.save": "Exchange rate",
		"delivery.settings.save": "Delivery days and times",
	};

	function kindWords(code) {
		return KIND[code] ? translate(KIND[code]) : code || "";
	}

	// Frappe takes a field's own formatter from the record type's fields wherever it shows the box.
	function mountKinds(frappe) {
		const fields = frappe.meta && frappe.meta.docfield_map && frappe.meta.docfield_map["Bridge Outgoing Change"];
		if (fields && fields.operation && !fields.operation.formatter) {
			fields.operation.formatter = function (value) {
				return kindWords(value);
			};
		}
	}

	const COLOUR = {
		Waiting: "blue",
		Sending: "blue",
		Sent: "green",
		"Will Retry": "orange",
		"Needs Attention": "red",
		"Not Confirmed": "red",
		Replaced: "gray",
		Cancelled: "gray",
	};

	const BUTTONS = {
		Waiting: ["cancel"],
		"Will Retry": ["try_again", "cancel"],
		"Needs Attention": ["try_again", "cancel"],
		"Not Confirmed": ["arrived", "not_arrived"],
	};

	const LABEL = {
		try_again: "Try again now",
		cancel: "Cancel this change",
		arrived: "It arrived",
		not_arrived: "It did not arrive",
		settle_reference: "Reference checked",
	};

	function describe(doc, canDecide) {
		const status = (doc && doc.status) || "Waiting";
		let text = TEXT[status] || "";
		if (status === "Waiting" && doc && doc.held_for && HELD[doc.held_for]) {
			text = HELD[doc.held_for];
		}
		if (status === "Cancelled" && doc && !doc.decided_by) {
			text = TAKEN_BACK;
		}
		if (status === "Needs Attention" && doc && doc.last_error_code === "fewer_at_store") {
			text = FEWER_AT_STORE;
		}
		let colour = COLOUR[status] || "gray";
		let buttons = (BUTTONS[status] || []).slice();
		if (status === "Sent" && doc && doc.nothing_told) {
			text = NOTHING_TOLD;
			colour = "gray";
		}
		if (status === "Sent" && doc && doc.id_problem) {
			text = REFERENCE_PROBLEM;
			colour = "orange";
			buttons = ["settle_reference"];
		}
		return {
			text: text,
			colour: colour,
			buttons: canDecide ? buttons : [],
		};
	}

	function canDecide(frappe) {
		return (
			frappe.session.user === "Administrator" ||
			frappe.user.has_role("PIM Manager") ||
			frappe.user.has_role("System Manager")
		);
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

	function mount(frm) {
		const frappe = globalThis.frappe;
		if (frm.is_new()) {
			return;
		}
		showFullNames(frm);
		const view = describe(frm.doc, canDecide(frappe));
		if (view.text) {
			frm.set_intro(translate(view.text), view.colour);
		}
		view.buttons.forEach(function (key) {
			frm.add_custom_button(translate(LABEL[key]), function () {
				ACTIONS[key](frm);
			});
		});
		// The product's own page leads here, and this is the way back to it.
		if (frm.doc.subject_doctype === "PIM Product Model" && frm.doc.subject_name) {
			frm.add_custom_button(translate("Back to the product"), function () {
				frappe.set_route("pim-home", "product", frm.doc.subject_name);
			});
		}
	}

	function run(frm, method, args) {
		globalThis.frappe.call({
			method: method,
			args: Object.assign({ name: frm.doc.name }, args),
			freeze: true,
			callback() {
				frm.reload_doc();
			},
		});
	}

	const NOTE_FIELD = {
		fieldname: "note",
		fieldtype: "Small Text",
		label: "Note",
		description: "A line for whoever reads this later: what you saw and why you decided so.",
	};

	const ACTIONS = {
		try_again(frm) {
			run(frm, METHODS.try_again, {});
		},
		cancel(frm) {
			globalThis.frappe.prompt(
				[Object.assign({}, NOTE_FIELD, { reqd: 1 })],
				function (values) {
					run(frm, METHODS.cancel, { note: values.note });
				},
				translate("Cancel this change"),
				translate("Cancel this change")
			);
		},
		arrived(frm) {
			globalThis.frappe.prompt(
				[
					{
						fieldname: "external_reference",
						fieldtype: "Data",
						label: "Store's Reference",
						description:
							"What the store calls the record, if you can see it there. Leave empty if you cannot.",
					},
					Object.assign({}, NOTE_FIELD, { reqd: 1 }),
				],
				function (values) {
					run(frm, METHODS.confirm, {
						arrived: 1,
						note: values.note,
						external_reference: values.external_reference,
					});
				},
				translate("It arrived"),
				translate("Mark as sent")
			);
		},
		settle_reference(frm) {
			globalThis.frappe.prompt(
				[Object.assign({}, NOTE_FIELD, { reqd: 1 })],
				function (values) {
					run(frm, METHODS.settle_reference, { note: values.note });
				},
				translate("Reference checked"),
				translate("Reference checked")
			);
		},
		not_arrived(frm) {
			globalThis.frappe.prompt(
				[Object.assign({}, NOTE_FIELD, { reqd: 1 })],
				function (values) {
					run(frm, METHODS.confirm, { arrived: 0, note: values.note });
				},
				translate("It did not arrive"),
				translate("Send it again")
			);
		},
	};

	// Frappe's words for `text`, with {0}, {1} ... filled from `args` in order.
	function translate(text, args) {
		const words = typeof globalThis.__ === "function" ? globalThis.__(text) : text;
		return String(words).replace(/\{(\d+)\}/g, (whole, index) => (args && index in args ? String(args[index]) : whole));
	}

	return {
		METHODS: METHODS,
		HELD: HELD,
		TEXT: TEXT,
		TAKEN_BACK: TAKEN_BACK,
		KIND: KIND,
		kindWords: kindWords,
		mountKinds: mountKinds,
		COLOUR: COLOUR,
		LABEL: LABEL,
		REFERENCE_PROBLEM: REFERENCE_PROBLEM,
		describe: describe,
		mount: mount,
		showFullNames: showFullNames,
	};
});
