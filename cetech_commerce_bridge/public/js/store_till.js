// Copyright (c) 2026, CETECH Ghana
// License: MIT. See license.txt

// ERPNext's till, from the start of a shift to its end, for a cashier who should not have to guess.
//
// Starting a shift   ERPNext asks for a company, a till and the opening amounts, and offers the site's
//                    default company. Whoever is named on one till finds that till filled in, and only
//                    counts the cash. The amounts are read once for a till, not again under the cashier's
//                    hands. (The Tab key after an amount: store_every_page.js.)
// An address         ERPNext asks for the words of the company's address on every sale, and of the customer's,
//                    which a cashier may not read, and left the till over it. They are not asked for: the
//                    sale has them once it is saved.
// A shift left open  ERPNext says that the entry is outdated and leaves the way to a menu. The same box
//                    now has the button.
// Taking the money   ERPNext puts the whole amount on Cash. Another way of paying that is pressed after it
//                    showed nothing, and the sale was booked as cash. The whole amount now moves to the way
//                    that was pressed. An amount somebody split is left as it is.
// A pack scanned     ERPNext finds the pack by its barcode and shows its price, and then puts one piece at
//                    the piece's price in the cart: a pack of six went out for the price of one. The unit
//                    that was scanned or pressed now stays, with its own price.
// A trade customer   Whoever buys at a price list of their own is named with it, because ERPNext shows 0.00
//                    and "Price is not set" for goods that list does not hold.
// A till of another  ERPNext starts every sale with the site's default company and changes it to the till's
// company            a moment later. In between it asked for the first one's address, and a red message about
//                    it lay over the dark button. A sale now starts with the till's own company.
// Closing a shift    A line over the POS Closing Entry says what to count and where to type it, and once it
//                    is submitted, how the count came out. After an earlier day's shift the next step is
//                    today's; after today's there is none.
//
// Only what is shown and filled in changes. ERPNext's own box, rules and rights do the work.
;(function (root, factory) {
	const api = factory();
	if (typeof module === "object" && module.exports) module.exports = api;
	if (root.frappe && root.$) api.wire(root);
})(typeof globalThis !== "undefined" ? globalThis : this, function () {
	"use strict";

	const TILL = "point-of-sale";
	// ERPNext's own words, by which its message is known in any language.
	const LEFT_OPEN = "The current POS opening entry is outdated. Please close it and create a new one.";

	// The box that starts a shift: it has these three, and nobody chose a till in it yet.
	function starts(dialog) {
		const fields = (dialog && dialog.fields_dict) || {};
		return Boolean(fields.company && fields.pos_profile && fields.balance_details && !fields.pos_profile.get_value());
	}

	// ERPNext reads a till's ways of paying again each time its name is left, also unchanged, and puts every
	// amount back to 0: whoever chose the till and went on to the cash typed into a row that was drawn again.
	function readOnce(dialog) {
		const till = dialog.fields_dict.pos_profile;
		const read = till.df && till.df.onchange;
		if (!read) return;
		let had = "";
		till.df.onchange = function (...args) {
			const now = till.get_value() || "";
			if (now === had) return undefined;
			had = now;
			return read.apply(this, args);
		};
	}

	async function fillStart(root, dialog) {
		const { frappe, __ } = root;
		dialog.set_title(__("Start your shift at the till"));
		dialog.get_primary_btn().text(__("Start the shift"));
		const { message } = await frappe.call("cetech_commerce_bridge.tills.my_tills");
		const mine = message || [];
		// Several tills, or none that names them: the choice stays theirs, in ERPNext's own box.
		if (mine.length !== 1 || !dialog.display || !starts(dialog)) return false;
		await dialog.set_value("company", mine[0].company);
		await dialog.set_value("pos_profile", mine[0].name);
		const at = root.document.activeElement;
		if (at && at.blur) at.blur();
		dialog.set_alert(
			__("This is your till. Count the cash in the drawer and type it as the Opening Amount of Cash."),
			"info",
		);
		return true;
	}

	function leftOpen(root, dialog) {
		const box = root.frappe.msg_dialog;
		return Boolean(box && dialog === box && root.cur_pos && box.msg_area && box.msg_area.text().includes(root.__(LEFT_OPEN)));
	}

	function sayLeftOpen(root, dialog) {
		const { frappe, __ } = root;
		const pos = root.cur_pos;
		const day = frappe.datetime.str_to_user(String(pos.pos_opening_time || "").slice(0, 10));
		dialog.set_title(__("Your last shift is still open"));
		dialog.msg_area.text(
			__("It was started on {0}. Count the cash in the drawer and close it. Then start today's shift.", [day]),
		);
		dialog.set_primary_action(__("Count the cash and close it"), () => {
			dialog.hide();
			pos.close_pos();
		});
		// Frappe hides this button again for the next message, which has none.
		dialog.get_primary_btn().removeClass("hide");
		dialog.has_primary_action = true;
	}

	function shown(root) {
		const { frappe } = root;
		if ((frappe.get_route() || [])[0] !== TILL) return;
		const dialog = root.cur_dialog;
		if (starts(dialog)) {
			readOnce(dialog);
			fillStart(root, dialog);
		} else if (leftOpen(root, dialog)) sayLeftOpen(root, dialog);
	}

	// The row that holds the whole amount although another way of paying was pressed, or null.
	function onTheOtherWay(doc, chosen) {
		const total = Number(doc.rounded_total) || Number(doc.grand_total) || 0;
		const paid = (doc.payments || []).filter((row) => Number(row.amount));
		if (!total || !chosen || paid.length !== 1 || paid[0] === chosen) return null;
		return Math.abs(Number(paid[0].amount) - total) < 0.005 ? paid[0] : null;
	}

	// After ERPNext's own answer to the press. A way pressed a second time is let go there: none is chosen then.
	async function wayPressed(root, mode) {
		const { frappe, __ } = root;
		const payment = root.cur_pos && root.cur_pos.payment;
		const doc = payment && root.cur_pos.frm && root.cur_pos.frm.doc;
		if (!doc || !payment.selected_mode || payment.selected_mode !== payment[`${mode}_control`]) return false;
		const chosen = (doc.payments || []).find((row) => payment.sanitize_mode_of_payment(row.mode_of_payment) === mode);
		const from = onTheOtherWay(doc, chosen);
		if (!from) return false;
		const total = from.amount;
		await frappe.model.set_value(from.doctype, from.name, "amount", 0);
		await frappe.model.set_value(chosen.doctype, chosen.name, "amount", total);
		payment.hide_zero_amount();
		frappe.show_alert({ message: __("The whole amount is now {0}.", [__(chosen.mode_of_payment)]), indicator: "blue" });
		return true;
	}

	// The prices on the screen changed with the customer: whose they are, and what 0.00 then means.
	function listOf(root, frm) {
		const { frappe, __ } = root;
		const pos = root.cur_pos;
		if ((frappe.get_route() || [])[0] !== TILL || !pos || frm !== pos.frm || !frm.doc.customer) return false;
		const own = pos.settings && pos.settings.selling_price_list;
		const list = frm.doc.selling_price_list;
		if (!own || !list || list === own) return false;
		frappe.show_alert(
			{
				message: __(
					"{0} buys at the price list {1}. Goods that show 0 have no price there: ask sales staff for one, or sell them to an ordinary customer.",
					[frm.doc.customer_name || frm.doc.customer, list].map((word) => frappe.utils.escape_html(word)),
				),
				indicator: "blue",
			},
			12,
		);
		return true;
	}

	function atTill(root, frm) {
		const pos = root.cur_pos;
		return Boolean((root.frappe.get_route() || [])[0] === TILL && pos && frm && frm === pos.frm);
	}

	// ERPNext answers in several calls, each started by the one before it.
	async function answered(root) {
		const { frappe } = root;
		for (let round = 0; round < 20; round++) {
			await frappe.after_ajax();
			await new Promise((resolve) => setTimeout(resolve, 0));
			if (!frappe.request.ajax_count) return;
		}
	}

	// The unit of each line as it was scanned or pressed, by the line's name: ERPNext clears it when it
	// reads the Item. Its price is then ERPNext's own for that unit.
	const pressed = new Map();

	function unitPressed(root, frm, doctype, name) {
		const row = atTill(root, frm) && root.frappe.get_doc(doctype, name);
		if (row && row.uom) pressed.set(name, row.uom);
	}

	async function keepUnit(root, frm, doctype, name) {
		const { frappe, __ } = root;
		const unit = pressed.get(name);
		if (!unit || !atTill(root, frm)) return false;
		pressed.delete(name);
		let row = frappe.get_doc(doctype, name);
		if (!row || !row.item_code || row.uom === unit) return false;
		await frappe.model.set_value(doctype, name, "uom", unit);
		await answered(root);
		row = frappe.get_doc(doctype, name);
		// ERPNext looked whether one piece is there. A pack needs all of its pieces.
		const pos = root.cur_pos;
		if (pos.allow_negative_stock || !row) return true;
		const { message } = await pos.get_available_stock(row.item_code, row.warehouse);
		const [there, stocked, below] = message || [];
		const holds = Number(row.conversion_factor) || 1;
		if (!stocked || below || Number(there) + 1e-9 >= Number(row.qty) * holds) return true;
		// As ERPNext takes a line out of the cart: the total follows the quantity.
		await frappe.model.set_value(doctype, name, "qty", 0);
		await answered(root);
		frappe.model.clear_doc(doctype, name);
		pos.update_cart_html(row, true);
		frappe.throw({
			title: __("Not enough for a whole {0}", [__(unit)]),
			message: __("One {0} of {1} holds {2} {3}, and {4} are left at {5}. Sell the single pieces instead.", [
				__(unit),
				frappe.utils.escape_html(row.item_name || row.item_code),
				holds,
				__(row.stock_uom),
				Number(there),
				frappe.utils.escape_html(row.warehouse),
			]),
		});
	}

	// The shift's own sums, after it was closed: what was counted against what was expected.
	function outcome(rows, words) {
		const off = (rows || []).filter((row) => Math.abs(Number(row.difference) || 0) >= 0.005);
		if (!off.length) return words.even;
		return off
			.map((row) => (row.difference < 0 ? words.short : words.over)(row.mode_of_payment, Math.abs(row.difference)))
			.join(" ");
	}

	// An earlier day's shift was closed today, so today's is still to be started. A shift closed on its own
	// day is the end of the day's work: nothing is asked for after it.
	function nextShift(doc, today) {
		return String(doc.posting_date) === today && String(doc.period_start_date).slice(0, 10) < today;
	}

	function closing(root, frm) {
		const { frappe, __ } = root;
		if (frm.doc.docstatus === 0 && frm.doc.pos_opening_entry) {
			frm.set_intro(
				__(
					"Count the cash in the drawer and type what you counted as its Closing Amount. ERPNext filled in what it expects there. Then press Save, and Submit.",
				),
				"blue",
			);
			// The count stands under every sale of the shift: a long way down after a busy day.
			frm.add_custom_button(__("Go to the count"), () => frm.scroll_to_field("payment_reconciliation"));
		}
		if (frm.doc.docstatus !== 1 || frm.doc.status === "Failed") return;
		const money = (amount) => frappe.format(amount, { fieldtype: "Currency" }, { only_value: true }, frm.doc);
		frm.set_intro(
			`${__("This shift is closed.")} ${outcome(frm.doc.payment_reconciliation, {
				even: __("What was counted is what was expected."),
				short: (way, amount) => __("{0}: {1} less than expected.", [__(way), money(amount)]),
				over: (way, amount) => __("{0}: {1} more than expected.", [__(way), money(amount)]),
			})}`,
			"green",
		);
		if (frm.doc.user !== frappe.session.user) return;
		const next = nextShift(frm.doc, frappe.datetime.get_today());
		const button = frm.add_custom_button(next ? __("Start today's shift") : __("Go to the till"), () => frappe.set_route(TILL));
		if (next) button.addClass("btn-primary");
	}

	// Only while the new sale is filled in: everywhere else the login's own default company stays.
	function startWithItsCompany(root, Controller) {
		const make = Controller.prototype.get_new_frm;
		Controller.prototype.get_new_frm = function (...args) {
			const { defaults } = root.frappe;
			const { company } = this;
			const own = { one: defaults.get_user_default, all: defaults.get_user_defaults };
			const isCompany = (key) => String(key).toLowerCase() === "company";
			if (company) {
				defaults.get_user_default = (key, ...more) => (isCompany(key) ? company : own.one.call(defaults, key, ...more));
				defaults.get_user_defaults = (key, ...more) => (isCompany(key) ? [company] : own.all.call(defaults, key, ...more));
			}
			try {
				return make.apply(this, args);
			} finally {
				defaults.get_user_default = own.one;
				defaults.get_user_defaults = own.all;
			}
		};
	}

	// The words of an address go on the sale and its receipt when the sale is saved. On the screen of the till
	// ERPNext asks for them too, the company's on every sale and the customer's where there is one, with a
	// question that a cashier's login may not ask: "Not permitted", and out of the till. Nothing at the till
	// shows them, so they are not asked for there. A right to read addresses would open every customer's.
	function askNoAddress(root, Controller) {
		const make = Controller.prototype.get_new_frm;
		Controller.prototype.get_new_frm = function (...args) {
			const frm = make.apply(this, args);
			if (frm && frm.cscript) frm.cscript.company_address = () => {};
			return frm;
		};
		const { utils } = root.erpnext;
		const ask = utils && utils.get_address_display;
		if (!ask || ask.askedAtNoTill) return;
		utils.get_address_display = function (frm, ...more) {
			return atTill(root, frm) ? undefined : ask.call(this, frm, ...more);
		};
		utils.get_address_display.askedAtNoTill = true;
	}

	// New Invoice stands dark in the corner all day, beside Checkout, Complete Order and New Order, and in
	// the middle of a sale it is the one button that leaves the sale. It stays there, light: the dark
	// button is the next thing of the sale in hand.
	function oneDarkButton(Controller) {
		const make = Controller.prototype.prepare_btns;
		if (!make) return;
		Controller.prototype.prepare_btns = function (...args) {
			const made = make.apply(this, args);
			const corner = this.page && this.page.btn_primary;
			if (corner) corner.removeAttr("data-variant");
			return made;
		};
	}

	// ERPNext loads its till after the page: this is done the moment it is there, before its first sale.
	function whenTillLoads(root, act) {
		const tills = root.erpnext && root.erpnext.PointOfSale;
		if (!tills) return;
		let Controller = tills.Controller;
		if (Controller) act(Controller);
		Object.defineProperty(tills, "Controller", {
			configurable: true,
			enumerable: true,
			get: () => Controller,
			set: (value) => {
				Controller = value;
				act(value);
			},
		});
	}

	function wire(root) {
		const { frappe, $ } = root;
		if (root.storeTillWired) return;
		root.storeTillWired = true;
		whenTillLoads(root, (Controller) => {
			startWithItsCompany(root, Controller);
			askNoAddress(root, Controller);
			oneDarkButton(Controller);
		});
		$(root.document).on("frappe.ui.Dialog:shown", () => shown(root));
		$(root.document).on("click.store_till", ".payment-modes .mode-of-payment", (event) => {
			// A press inside the box of an amount is typing, not choosing.
			if (event.target === event.currentTarget) wayPressed(root, event.currentTarget.getAttribute("data-mode"));
		});
		// The till writes one or the other, as POS Settings say.
		["Sales Invoice Item", "POS Invoice Item"].forEach((doctype) =>
			frappe.ui.form.on(doctype, {
				item_code: (frm, cdt, cdn) => void unitPressed(root, frm, cdt, cdn),
				qty: (frm, cdt, cdn) => keepUnit(root, frm, cdt, cdn),
			}),
		);
		frappe.ui.form.on("Sales Invoice", { selling_price_list: (frm) => void listOf(root, frm) });
		frappe.ui.form.on("POS Closing Entry", {
			refresh: (frm) => closing(root, frm),
			// The count was typed far down the page, and what came of it stands at the top.
			on_submit: () => frappe.utils.scroll_to(0),
		});
	}

	return { LEFT_OPEN, askNoAddress, closing, fillStart, keepUnit, leftOpen, listOf, nextShift, oneDarkButton, onTheOtherWay, outcome, readOnce, sayLeftOpen, shown, startWithItsCompany, starts, unitPressed, wayPressed, whenTillLoads, wire };
});
