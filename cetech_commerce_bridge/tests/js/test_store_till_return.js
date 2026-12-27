// Copyright (c) 2026, CETECH Ghana
// License: MIT. See license.txt

const assert = require("node:assert/strict");
const test = require("node:test");

const back = require("../../public/js/store_till_return.js");

const words = (text, values = []) => text.replace(/\{(\d)\}/g, (_, at) => values[at]);
const line = (name, sold, came = 0) => ({ name, item: name.toUpperCase(), unit: "Nos", sold, back: came });
const row = (of, qty, more = {}) => ({ name: `r-${of}`, doctype: "Sales Invoice Item", sales_invoice_item: of, qty, rate: 25, warehouse: "Shelf", ...more });

// The till with a return open in it, and ERPNext's own parts as far as they are used here.
function till({ sale = {}, items = [], payments = [], total = -75, isReturn = 1 } = {}) {
	const went = [];
	const listeners = {};
	const chain = { text: (say) => (went.push(say), chain), css: (_name, value) => (went.push(`press ${value || "ok"}`), chain) };
	const component = { find: (what) => ({ ...chain, remove: () => went.push(`remove ${what}`) }), children: () => ({ addClass: () => {}, removeClass: () => {} }), append: (html) => went.push(html), is: () => false };
	const doc = { doctype: "Sales Invoice", name: "new-1", __islocal: 1, is_return: isReturn, return_against: isReturn ? "S-1" : null, docstatus: 0, items, payments, grand_total: total, rounded_total: 0 };
	const frm = {
		doc,
		cscript: { calculate_paid_amount: () => went.push("paid amount") },
		clear_table: (table) => (doc[table] = []),
		add_child: (table, values) => (doc[table].push(values), values),
		dirty: () => went.push("dirty"),
	};
	const sold = { day: "2026-12-27", customer: "Walk In", broken: "Broken", ways: [{ way: "Cash", type: "Cash", account: "Drawer", amount: 75 }], lines: [line("a", 3)], ...sale };
	const pos = {
		frm,
		settings: { warehouse: "Shelf" },
		item_selector: { $component: component },
		cart: { $component: component, load_invoice: () => "filled" },
		payment: { $component: component, checkout: () => went.push("the page of the money") },
		recent_order_list: { $component: component, status_field: { set_value: (value) => went.push(`list ${value}`) } },
		order_summary: { toggle_component: (show) => went.push(`beside the list ${show}`), toggle_summary_placeholder: () => went.push("choose a sale") },
		toggle_recent_order_list: (show) => went.push(`ERPNext's list ${show}`),
		on_cart_update: async () => went.push("a sale's own scan"),
		load_new_invoice_on_pos: () => went.push("a new sale"),
	};
	const root = {
		cur_pos: pos,
		__: words,
		document: { addEventListener: (event, act) => (listeners[event] = [...(listeners[event] || []), act]) },
		frappe: {
			after_ajax: async () => {},
			call: async ({ method, args }) => (went.push(`${method.split(".").pop()} ${args.name}`), { message: sold }),
			datetime: { str_to_user: (day) => day.split("-").reverse().join("-") },
			format: (amount) => `GHS ${Number(amount).toFixed(2)}`,
			get_route: () => ["point-of-sale"],
			model: { can_delete: () => false, clear_doc: () => {}, set_value: async () => {} },
			request: { ajax_count: 0 },
			show_alert: ({ message }) => went.push(message),
			ui: { form: { on: (doctype) => went.push(`handler on ${doctype}`) } },
			utils: { escape_html: (say) => say },
		},
	};
	root.$ = () => ({ on: () => {} });
	return { root, pos, frm, doc, sold, went, listeners };
}

const opened = (it) => (it.pos.storeReturn = { of: "S-1", sale: it.sold, out: {} });

test("each line says how many still can come back, and one that came back whole is gone", () => {
	const sale = { lines: [line("a", 3, 1), line("b", 2, 2), line("c", 1)] };
	const found = back.lines(sale, { items: [row("a", -2)] });
	assert.deepEqual(found.map((one) => [one.name, one.most, one.count]), [["a", 2, 2], ["c", 1, 0]]);
});

test("a number is read as somebody types it, and never more than was sold", () => {
	assert.equal(back.pieces("2", 3), 2);
	assert.equal(back.pieces("-2", 3), 2);
	assert.equal(back.pieces("1,5", 3), 1.5);
	assert.equal(back.pieces("30", 3), 3);
	assert.equal(back.pieces("two", 3), null);
});

test("the money goes back on one way where that paid for it, and is shared out where none did", () => {
	const ways = [{ way: "Cash", amount: 20 }, { way: "Mobile Money", amount: 17 }];
	assert.deepEqual(back.moneyBack(12, ways), { Cash: 12, "Mobile Money": 0 });
	assert.deepEqual(back.moneyBack(37, ways), { Cash: 20, "Mobile Money": 17 });
	assert.deepEqual(back.moneyBack(17, [{ way: "Cash", amount: 5 }, ways[1]]), { Cash: 0, "Mobile Money": 17 });
	assert.deepEqual(back.moneyBack(38, ways), { Cash: 21, "Mobile Money": 17 }, "what the till rounded up");
	assert.deepEqual(back.moneyBack(1, [{ way: "Cash", amount: 0 }]), { Cash: 1 });
});

test("a sale paid two ways gives its money back, although ERPNext left both at 0", () => {
	const it = till({ total: -25, payments: [{ mode_of_payment: "Cash", amount: 0 }, { mode_of_payment: "Mobile Money", amount: 0 }], sale: { ways: [{ way: "Cash", type: "Cash", account: "Drawer", amount: 8 }, { way: "Mobile Money", type: "Phone", account: "Momo", amount: 17 }] } });
	opened(it);
	assert.equal(back.shareOut(it.root, it.frm), true);
	assert.deepEqual(it.doc.payments, [
		{ mode_of_payment: "Cash", type: "Cash", account: "Drawer", amount: -8 },
		{ mode_of_payment: "Mobile Money", type: "Phone", account: "Momo", amount: -17 },
	]);
	assert.ok(it.went.includes("paid amount") && it.went.includes("dirty"));
});

test("the second return of a Mobile Money sale is not paid out of the till's cash", () => {
	for (const amount of [0, 25, -25]) {
		const it = till({ total: -25, payments: [{ mode_of_payment: "Cash", amount }], sale: { ways: [{ way: "Mobile Money", type: "Phone", account: "Momo", amount: 25 }] } });
		opened(it);
		assert.equal(back.shareOut(it.root, it.frm), true);
		assert.deepEqual(it.doc.payments.map((one) => [one.mode_of_payment, one.amount]), [["Mobile Money", -25]]);
	}
});

test("money that already stands the way it came is left alone", () => {
	const it = till({ payments: [{ mode_of_payment: "Cash", amount: -75 }] });
	opened(it);
	assert.equal(back.shareOut(it.root, it.frm), false);
	it.sold.ways = [];
	it.doc.payments = [];
	assert.equal(back.shareOut(it.root, it.frm), false, "a sale nobody paid for has nothing to give back");
});

test("the question is asked beside the cart, with what came back before and where broken goods go", () => {
	const it = till({ items: [row("a", -2, { warehouse: "Broken" })], sale: { lines: [line("a", 3, 1)] } });
	const page = back.html(it.root, opened(it), it.doc);
	assert.match(page, /What does the customer bring back\?/);
	assert.match(page, /From sale S-1 of 27-12-2026, Walk In\./);
	assert.match(page, /3 Nos sold · GHS 25\.00 each · 1 came back before/);
	assert.match(page, /value="2"/);
	assert.match(page, /<input type="checkbox" data-broken checked>/);
	it.sold.broken = null;
	const without = back.html(it.root, it.pos.storeReturn, it.doc);
	assert.doesNotMatch(without, /checkbox/);
	assert.match(without, /Tell a storekeeper about broken pieces/);
});

test("what is wrong is said on the page, not in a corner over the dark button", () => {
	const it = till({ items: [row("a", -3)] });
	const state = opened(it);
	state.says = { line: "a", text: "At most 3 can come back: the customer has no more of them." };
	assert.match(back.html(it.root, state, it.doc), /<div role="status"[^>]*>At most 3 can come back/);
	state.says = { text: "A return is open." };
	assert.match(back.html(it.root, state, it.doc), /<p role="status"[^>]*>A return is open/);
});

test("the page opens when ERPNext fills the cart with a return, and a new sale closes it", async () => {
	const it = till({ items: [row("a", -3)] });
	assert.equal(back.pressed(it.root), true);
	assert.equal(it.pos.cart.load_invoice(), "filled");
	await new Promise((resolve) => setTimeout(resolve, 20));
	assert.equal(it.pos.storeReturn.of, "S-1");
	assert.ok(it.went.includes("what_was_sold S-1"));
	assert.ok(it.went.includes("Next: give back GHS 75.00"));
	assert.ok(it.went.includes("The money is given back: finish the return"));
	it.doc.is_return = 0;
	it.pos.cart.load_invoice();
	await new Promise((resolve) => setTimeout(resolve, 5));
	assert.equal(it.pos.storeReturn, null);
	assert.deepEqual(it.went.slice(-3), ["Checkout", "press ok", "Complete Order"], "ERPNext's own words again");
});

test("with nothing on it the button asks for the count, and while a count is worked out it waits", () => {
	const it = till();
	back.buttons(it.root, it.frm, true, true);
	assert.deepEqual(it.went.slice(0, 2), ["Say first what comes back", "press none"]);
});

test("no handler stands on the form's events: one there put sales on another company's till", () => {
	const it = till();
	back.wire(it.root);
	assert.deepEqual(it.went.filter((one) => one.startsWith("handler on")), []);
	assert.deepEqual(Object.keys(it.listeners).sort(), ["click", "keydown"]);
});

test("a scan during a return is answered on the page, and one during a sale is ERPNext's", async () => {
	const it = till({ items: [row("a", -3)] });
	back.pressed(it.root);
	await it.pos.on_cart_update({});
	assert.ok(it.went.includes("a sale's own scan"));
	opened(it);
	it.went.length = 0;
	await it.pos.on_cart_update({});
	assert.ok(!it.went.includes("a sale's own scan"));
	assert.match(it.pos.storeReturn.says.text, /A return is open/);
});

test("the money is worked out just before its page opens, and the list opens at the paid sales", () => {
	const it = till({ payments: [{ mode_of_payment: "Cash", amount: 0 }] });
	back.pressed(it.root);
	back.pressed(it.root);
	assert.equal(it.went.filter((one) => one === "list Paid").length, 1, "once: later the choice is the cashier's");
	opened(it);
	it.pos.payment.checkout();
	assert.equal(it.doc.payments[0].amount, -75);
	assert.equal(it.went.at(-1), "the page of the money");
});

test("pieces with a serial number are named, not counted", async () => {
	const numbered = { ...line("a", 3, 1), numbers: ["N-1", "N-3"], batches: ["LOT-7"] };
	const it = till({ items: [row("a", -2, { serial_no: "N-3\nN-1" })], sale: { lines: [numbered] } });
	const state = opened(it);
	const page = back.html(it.root, state, it.doc);
	assert.match(page, /Tick the numbers that come back:/);
	assert.match(page, /data-number="N-1"[^>]* checked>/);
	assert.match(page, /data-number="N-3"[^>]* checked>/);
	assert.match(page, /batch LOT-7/);
	assert.doesNotMatch(page, /data-step/, "no plus and minus beside the numbers");

	const set = [];
	it.pos.update_cart_html = () => {};
	it.root.frappe.model.set_value = async (_doctype, _name, field, value) => set.push([field, value]);
	await back.setNumbers(it.root, it.frm, "a", ["N-3"]);
	assert.deepEqual(set, [["qty", -1]]);
	assert.equal(it.doc.items[0].serial_no, "N-3");
	assert.equal(it.doc.items[0].use_serial_batch_fields, 1);
});

test("a line without a number that was ticked again gets its row back with that number", async () => {
	const it = till({ items: [], sale: { lines: [{ ...line("a", 2), numbers: ["N-1", "N-2"] }] } });
	const state = opened(it);
	state.out.a = { name: "old", sales_invoice_item: "a", serial_no: "N-1\nN-2", rate: 25 };
	it.frm.add_child = () => (it.doc.items.push({ name: "new", doctype: "Sales Invoice Item" }), it.doc.items.at(-1));
	it.pos.update_cart_html = () => {};
	await back.setNumbers(it.root, it.frm, "a", ["N-2"]);
	assert.deepEqual(it.doc.items.map((one) => [one.name, one.serial_no, one.sales_invoice_item]), [["new", "N-2", "a"]]);
});

test("straight after a sale the list of sales has its place for the sale that is pressed", () => {
	const it = till({ isReturn: 0 });
	back.pressed(it.root);
	it.went.length = 0;
	it.pos.toggle_recent_order_list(true);
	assert.deepEqual(it.went, ["ERPNext's list true"], "before a sale is booked ERPNext does it by itself");
	it.doc.docstatus = 1;
	it.went.length = 0;
	it.pos.toggle_recent_order_list(true);
	assert.deepEqual(it.went, ["ERPNext's list true", "beside the list true", "choose a sale"]);
	it.went.length = 0;
	it.pos.toggle_recent_order_list(false);
	assert.deepEqual(it.went, ["ERPNext's list false"]);
});
