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
