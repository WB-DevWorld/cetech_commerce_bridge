// Copyright (c) 2026, CETECH Ghana
// License: MIT. See license.txt

const assert = require("node:assert/strict");
const test = require("node:test");

const till = require("../../public/js/store_till.js");

const words = (text, values = []) => text.replace(/\{(\d)\}/g, (_, at) => values[at]);

function desk({ tills = [], route = "point-of-sale", today = "2026-12-27", user = "ama@example.com" } = {}) {
	const went = [];
	const on = {};
	const root = {
		__: words,
		document: { activeElement: { blur: () => went.push("blur") } },
		frappe: {
			call: async (method) => {
				went.push(method);
				return { message: tills };
			},
			datetime: { get_today: () => today, str_to_user: (day) => day.split("-").reverse().join("-") },
			format: (amount) => `GHS ${Number(amount).toFixed(2)}`,
			get_route: () => [route],
			session: { user },
			set_route: (to) => went.push(to),
			ui: { form: { on: (doctype, events) => (on[doctype] = events) } },
			utils: { escape_html: (text) => text, scroll_to: (to) => went.push(`scroll ${to}`) },
		},
	};
	root.$ = () => ({ on: (event, ...rest) => (on[event] = rest.pop()) });
	return { root, went, on };
}

function button() {
	const it = { words: "", classes: new Set() };
	return Object.assign(it, {
		text: (say) => ((it.words = say), it),
		addClass: (name) => (it.classes.add(name), it),
		removeClass: (name) => (it.classes.delete(name), it),
	});
}

function startBox({ chosen = "" } = {}) {
	const values = { pos_profile: chosen };
	const box = { display: true, main: button(), title: "Create POS Opening Entry", said: "", values };
	return Object.assign(box, {
		fields_dict: { company: {}, balance_details: {}, pos_profile: { get_value: () => values.pos_profile } },
		get_primary_btn: () => box.main,
		set_alert: (text) => (box.said = text),
		set_title: (title) => (box.title = title),
		set_value: async (field, value) => (values[field] = value),
	});
}

const MINE = { name: "Shop Till", company: "The Shop" };

test("the one till that names the cashier is filled in, and only the cash is left to count", async () => {
	const { root, went } = desk({ tills: [MINE] });
	const box = startBox();
	assert.equal(await till.fillStart(root, box), true);
	assert.deepEqual(box.values, { company: "The Shop", pos_profile: "Shop Till" });
	assert.equal(box.title, "Start your shift at the till");
	assert.equal(box.main.words, "Start the shift");
	assert.match(box.said, /Count the cash in the drawer/);
	assert.ok(went.includes("blur"), "no list stays open over the box");
});

test("with two tills, or none that names them, the choice stays the cashier's", async () => {
	for (const tills of [[], [MINE, { name: "Second Till", company: "The Shop" }]]) {
		const { root } = desk({ tills });
		const box = startBox();
		assert.equal(await till.fillStart(root, box), false);
		assert.deepEqual(box.values, { pos_profile: "" });
		assert.equal(box.said, "");
	}
});

test("a till chosen while the question was on its way is left alone", async () => {
	const { root } = desk({ tills: [MINE] });
	const box = startBox();
	const filling = till.fillStart(root, box);
	box.values.pos_profile = "Second Till";
	assert.equal(await filling, false);
	assert.equal(box.values.pos_profile, "Second Till");
});

function message(root, text) {
	const box = { display: true, main: button(), hidden: false, area: text };
	Object.assign(box, {
		get_primary_btn: () => box.main,
		hide: () => (box.hidden = true),
		msg_area: { text: (say) => (say === undefined ? box.area : (box.area = say)) },
		set_primary_action: (label, act) => Object.assign(box, { label, act }),
		set_title: (title) => (box.title = title),
	});
	box.main.addClass("hide");
	root.frappe.msg_dialog = box;
	root.cur_dialog = box;
	return box;
}

test("a shift left open says since when, and has the button that closes it", () => {
	const { root, on } = desk();
	till.wire(root);
	let closed = 0;
	root.cur_pos = { pos_opening_time: "2026-12-26 08:00:00", close_pos: () => (closed += 1) };
	const box = message(root, till.LEFT_OPEN);
	on["frappe.ui.Dialog:shown"]();
	assert.equal(box.title, "Your last shift is still open");
	assert.match(box.area, /started on 26-12-2026/);
	assert.equal(box.label, "Count the cash and close it");
	assert.equal(box.main.classes.has("hide"), false);
	box.act();
	assert.equal(box.hidden, true);
	assert.equal(closed, 1);
});

test("any other message at the till, and the same box on another page, stay as they are", () => {
	const { root, on } = desk();
	till.wire(root);
	root.cur_pos = { pos_opening_time: "2026-12-26 08:00:00" };
	const other = message(root, "Not enough on the shelf");
	on["frappe.ui.Dialog:shown"]();
	assert.equal(other.area, "Not enough on the shelf");
	assert.equal(other.label, undefined);

	const elsewhere = desk({ route: "Form", tills: [MINE] });
	till.wire(elsewhere.root);
	elsewhere.root.cur_dialog = startBox();
	elsewhere.on["frappe.ui.Dialog:shown"]();
	assert.deepEqual(elsewhere.went, []);
});

function paying({ cash = 270, momo = 0, pressed = "mobile_money", total = 270, rounded = 270 } = {}) {
	const at = desk();
	const rows = [
		{ doctype: "Sales Invoice Payment", name: "a", mode_of_payment: "Cash", amount: cash },
		{ doctype: "Sales Invoice Payment", name: "b", mode_of_payment: "Mobile Money", amount: momo },
	];
	const payment = {
		cash_control: { is: "cash" },
		mobile_money_control: { is: "momo" },
		sanitize_mode_of_payment: (way) => way.replace(/ +/g, "_").toLowerCase(),
		hide_zero_amount: () => at.went.push("hidden"),
	};
	payment.selected_mode = pressed ? payment[`${pressed}_control`] : "";
	at.root.cur_pos = { payment, frm: { doc: { grand_total: total, rounded_total: rounded, payments: rows } } };
	at.root.frappe.model = {
		set_value: async (_, name, field, value) => (rows.find((row) => row.name === name)[field] = value),
	};
	at.root.frappe.show_alert = (alert) => (at.said = alert.message);
	return Object.assign(at, { amounts: () => rows.map((row) => row.amount) });
}

test("the whole amount moves to the way of paying that is pressed, and back again", async () => {
	const at = paying();
	assert.equal(await till.wayPressed(at.root, "mobile_money"), true);
	assert.deepEqual(at.amounts(), [0, 270]);
	assert.equal(at.said, "The whole amount is now Mobile Money.");
	const back = paying({ cash: 0, momo: 270, pressed: "cash" });
	await till.wayPressed(back.root, "cash");
	assert.deepEqual(back.amounts(), [270, 0]);
	const returned = paying({ cash: -270, total: -270, rounded: -270 });
	await till.wayPressed(returned.root, "mobile_money");
	assert.deepEqual(returned.amounts(), [0, -270], "a refund goes back the way it was paid");
});

test("an amount somebody split, change to give, and a way let go again are left alone", async () => {
	for (const how of [{ cash: 100, momo: 170 }, { cash: 100 }, { cash: 300 }, { pressed: "" }, { cash: 0 }]) {
		const at = paying(how);
		const before = at.amounts();
		assert.equal(await till.wayPressed(at.root, "mobile_money"), false, JSON.stringify(how));
		assert.deepEqual(at.amounts(), before);
	}
	const { root } = desk();
	assert.equal(await till.wayPressed(root, "cash"), false, "no sale at all");
});

test("only a press on the way itself counts, not one inside its amount", async () => {
	const at = paying();
	till.wire(at.root);
	const way = { getAttribute: () => "mobile_money" };
	at.on["click.store_till"]({ target: {}, currentTarget: way });
	await new Promise((done) => setTimeout(done));
	assert.deepEqual(at.amounts(), [270, 0]);
	at.on["click.store_till"]({ target: way, currentTarget: way });
	await new Promise((done) => setTimeout(done));
	assert.deepEqual(at.amounts(), [0, 270]);
});

function form(doc) {
	const frm = { doc, buttons: {}, said: null };
	return Object.assign(frm, {
		add_custom_button: (label, act) => ((frm.buttons[label] = Object.assign(button(), { act })), frm.buttons[label]),
		scroll_to_field: (field) => (frm.at = field),
		set_intro: (text, colour) => (frm.said = [text, colour]),
	});
}

const SHIFT = {
	docstatus: 1,
	status: "Submitted",
	user: "ama@example.com",
	pos_opening_entry: "POS-OPE-1",
	posting_date: "2026-12-27",
	period_start_date: "2026-12-26 08:00:00",
	payment_reconciliation: [{ mode_of_payment: "Cash", difference: 0 }],
};

test("before it is submitted, closing says what to count and leads to where it is typed", () => {
	const { root } = desk();
	const frm = form({ ...SHIFT, docstatus: 0 });
	till.closing(root, frm);
	assert.match(frm.said[0], /Count the cash in the drawer/);
	frm.buttons["Go to the count"].act();
	assert.equal(frm.at, "payment_reconciliation");
	const empty = form({ docstatus: 0 });
	till.closing(root, empty);
	assert.equal(empty.said, null);
});

test("after an earlier day's shift the next step is today's; after today's there is none", () => {
	const { root, went } = desk();
	const late = form(SHIFT);
	till.closing(root, late);
	assert.deepEqual(late.said, ["This shift is closed. What was counted is what was expected.", "green"]);
	assert.ok(late.buttons["Start today's shift"].classes.has("btn-primary"));
	late.buttons["Start today's shift"].act();
	assert.deepEqual(went, ["point-of-sale"]);

	const today = form({ ...SHIFT, period_start_date: "2026-12-27 08:00:00" });
	till.closing(root, today);
	assert.equal(today.buttons["Go to the till"].classes.has("btn-primary"), false);
});

test("a count that does not come out says how much, for each way of paying", () => {
	const { root } = desk();
	const frm = form({
		...SHIFT,
		payment_reconciliation: [
			{ mode_of_payment: "Cash", difference: -5 },
			{ mode_of_payment: "Mobile Money", difference: 2 },
			{ mode_of_payment: "Card", difference: null },
		],
	});
	till.closing(root, frm);
	assert.equal(
		frm.said[0],
		"This shift is closed. Cash: GHS 5.00 less than expected. Mobile Money: GHS 2.00 more than expected.",
	);
});

test("somebody else's closing has no way to the till, and one that failed keeps ERPNext's own words", () => {
	const { root } = desk({ user: "head@example.com" });
	const other = form(SHIFT);
	till.closing(root, other);
	assert.deepEqual(other.buttons, {});
	const failed = form({ ...SHIFT, status: "Failed" });
	till.closing(root, failed);
	assert.equal(failed.said, null);
});

test("a customer with a price list of their own is named with it, and the till's own list says nothing", () => {
	const { root } = desk();
	const said = [];
	root.frappe.show_alert = ({ message }) => said.push(message);
	const frm = { doc: { customer: "C-1", customer_name: "The Kiosk", selling_price_list: "Trade (before VAT)" } };
	root.cur_pos = { frm, settings: { selling_price_list: "Shelf (incl. VAT)" } };
	assert.equal(till.listOf(root, frm), true);
	assert.match(said[0], /^The Kiosk buys at the price list Trade \(before VAT\)\. Goods that show 0 have no price there/);

	frm.doc.selling_price_list = "Shelf (incl. VAT)";
	assert.equal(till.listOf(root, frm), false);
	assert.equal(till.listOf(root, { doc: { customer: "C-1", selling_price_list: "Trade (before VAT)" } }), false);
	assert.equal(said.length, 1);
	const away = desk({ route: "Form" }).root;
	away.cur_pos = { frm, settings: { selling_price_list: "Another" } };
	assert.equal(till.listOf(away, frm), false);
});

// The till with one line as ERPNext leaves it: it has read the Item and put its own unit and price back.
function cart({ there = 72, stocked = true, below = false, route = "point-of-sale" } = {}) {
	const at = desk({ route });
	const prices = { Piece: [6, 1], Pack: [33, 6] };
	const line = { name: "L1", item_code: "BRUSH", item_name: "Toothbrush", qty: 1, stock_uom: "Piece", uom: "Pack", warehouse: "Shop" };
	const lines = [line];
	const frm = { doc: { items: lines } };
	const { root } = at;
	root.cur_pos = {
		frm,
		allow_negative_stock: false,
		get_available_stock: async () => ({ message: [there, stocked, below] }),
		update_cart_html: (row, gone) => at.went.push(gone ? `gone ${row.uom}` : "drawn"),
	};
	Object.assign(root.frappe, {
		after_ajax: async () => {},
		get_doc: (_, name) => lines.find((row) => row.name === name),
		model: {
			clear_doc: (_, name) => lines.splice(lines.findIndex((row) => row.name === name), 1),
			set_value: async (_, name, field, value) => {
				line[field] = value;
				if (field === "uom") [line.rate, line.conversion_factor] = prices[value];
			},
		},
		request: { ajax_count: 0 },
		throw: (box) => {
			throw Object.assign(new Error(box.message), box);
		},
	});
	// ERPNext's own part, between the two events of ours.
	const reads = () => Object.assign(line, { uom: "Piece", rate: 6, conversion_factor: 1 });
	return Object.assign(at, { frm, line, lines, reads });
}

test("a pack that was scanned stays a pack, at the pack's price", async () => {
	const at = cart();
	till.unitPressed(at.root, at.frm, "Sales Invoice Item", "L1");
	at.reads();
	assert.equal(await till.keepUnit(at.root, at.frm, "Sales Invoice Item", "L1"), true);
	assert.deepEqual([at.line.uom, at.line.rate, at.line.conversion_factor], ["Pack", 33, 6]);
	// Once only: a quantity typed later, or a unit the cashier then chooses, is left alone.
	at.reads();
	assert.equal(await till.keepUnit(at.root, at.frm, "Sales Invoice Item", "L1"), false);
	assert.equal(at.line.uom, "Piece");
});

test("a single piece, and the same form anywhere but at the till, stay as ERPNext has them", async () => {
	const piece = cart();
	piece.line.uom = "Piece";
	till.unitPressed(piece.root, piece.frm, "Sales Invoice Item", "L1");
	piece.reads();
	assert.equal(await till.keepUnit(piece.root, piece.frm, "Sales Invoice Item", "L1"), false);
	const desk = cart({ route: "Form" });
	till.unitPressed(desk.root, desk.frm, "Sales Invoice Item", "L1");
	desk.reads();
	assert.equal(await till.keepUnit(desk.root, desk.frm, "Sales Invoice Item", "L1"), false);
	assert.equal(desk.line.uom, "Piece");
});

test("a pack is sold only while all its pieces are there", async () => {
	const at = cart({ there: 5 });
	till.unitPressed(at.root, at.frm, "Sales Invoice Item", "L1");
	at.reads();
	await assert.rejects(till.keepUnit(at.root, at.frm, "Sales Invoice Item", "L1"), {
		title: "Not enough for a whole Pack",
		message: "One Pack of Toothbrush holds 6 Piece, and 5 are left at Shop. Sell the single pieces instead.",
	});
	assert.deepEqual(at.lines, [], "the line is out of the cart");
	assert.deepEqual(at.went, ["gone Pack"]);
	// Where ERPNext may sell below nothing, or the goods are not counted, it does so for a pack too.
	for (const other of [{ there: 5, below: true }, { there: 0, stocked: false }]) {
		const free = cart(other);
		till.unitPressed(free.root, free.frm, "Sales Invoice Item", "L1");
		free.reads();
		assert.equal(await till.keepUnit(free.root, free.frm, "Sales Invoice Item", "L1"), true);
		assert.equal(free.line.uom, "Pack");
	}
});

test("both forms the till may write are watched: before ERPNext reads the Item, and after it", () => {
	const at = desk();
	till.wire(at.root);
	for (const doctype of ["Sales Invoice Item", "POS Invoice Item"]) {
		assert.deepEqual(Object.keys(at.on[doctype]), ["item_code", "qty"], doctype);
	}
});

test("a sale starts with the company of its till, and the login's own default comes back after it", () => {
	const own = { get_user_default: (key) => (key === "company" ? "The Site's" : "own"), get_user_defaults: () => ["The Site's"] };
	const defaults = { ...own };
	const root = { frappe: { defaults } };
	class Controller {
		get_new_frm() {
			if (this.fails) throw new Error("no form");
			return [defaults.get_user_default("company"), defaults.get_user_defaults("Company")[0], defaults.get_user_default("currency")];
		}
	}
	till.startWithItsCompany(root, Controller);
	const pos = Object.assign(new Controller(), { company: "The Shop" });
	assert.deepEqual(pos.get_new_frm(), ["The Shop", "The Shop", "own"]);
	assert.equal(defaults.get_user_default("company"), "The Site's");
	pos.fails = true;
	assert.throws(() => pos.get_new_frm(), /no form/);
	assert.deepEqual(defaults.get_user_defaults("Company"), ["The Site's"]);
	assert.deepEqual(new Controller().get_new_frm()[0], "The Site's", "a till without a company is ERPNext's own");
});

test("the ways of paying of a till are read once, not again when its name is left", () => {
	const read = [];
	const box = startBox();
	box.fields_dict.pos_profile.df = { onchange: () => read.push(box.values.pos_profile) };
	till.readOnce(box);
	const left = () => box.fields_dict.pos_profile.df.onchange();
	left();
	assert.deepEqual(read, [], "nothing is chosen yet");
	box.values.pos_profile = "Shop Till";
	left();
	left();
	assert.deepEqual(read, ["Shop Till"], "the cash that was typed meanwhile stays");
	box.values.pos_profile = "Second Till";
	left();
	assert.deepEqual(read, ["Shop Till", "Second Till"]);
	// A box of ERPNext that reads them in another way is left as it is.
	till.readOnce(startBox());
});

test("the till asks for the words of no address, and every other form still does", () => {
	const asked = [];
	const utils = { get_address_display: (frm, field) => asked.push([frm.name, field]) };
	const { root } = desk();
	root.erpnext = { utils };
	class Controller {
		get_new_frm() {
			return { name: "sale", cscript: { company_address: () => asked.push("company"), customer: "stays" } };
		}
	}
	till.askNoAddress(root, Controller);
	till.askNoAddress(root, class extends Controller {});
	const frm = new Controller().get_new_frm();
	root.cur_pos = { frm };
	frm.cscript.company_address();
	assert.equal(frm.cscript.customer, "stays");
	utils.get_address_display(frm, "customer_address");
	assert.deepEqual(asked, []);
	utils.get_address_display({ name: "a desk sale" }, "customer_address");
	assert.deepEqual(asked, [["a desk sale", "customer_address"]]);
});

test("New Invoice stays in the corner of the till and is not dark beside the sale's own next button", () => {
	// Frappe's buttons in the head of a page are dark by data-variant="solid", not by a class.
	const looks = { "data-variant": "solid", "data-label": "New Invoice" };
	const corner = { removeAttr: (one) => (delete looks[one], corner) };
	class Controller {
		prepare_btns() {
			this.page = { btn_primary: corner };
			return "made";
		}
	}
	till.oneDarkButton(Controller);
	assert.equal(new Controller().prepare_btns(), "made");
	assert.deepEqual(looks, { "data-label": "New Invoice" });
	// A till of ERPNext that makes its buttons in another way is left as it is.
	till.oneDarkButton(class {});
});

test("ERPNext's till is changed the moment it is there, whether it loads before the page or after it", () => {
	const seen = [];
	const early = { erpnext: { PointOfSale: { Controller: "first" } } };
	till.whenTillLoads(early, (Controller) => seen.push(Controller));
	early.erpnext.PointOfSale.Controller = "again";
	assert.equal(early.erpnext.PointOfSale.Controller, "again");
	const late = { erpnext: { PointOfSale: {} } };
	till.whenTillLoads(late, (Controller) => seen.push(Controller));
	late.erpnext.PointOfSale.Controller = "late";
	till.whenTillLoads({}, () => seen.push("never"));
	assert.deepEqual(seen, ["first", "again", "late"]);
});
