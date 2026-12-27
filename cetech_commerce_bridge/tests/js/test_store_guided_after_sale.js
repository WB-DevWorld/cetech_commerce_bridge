const test = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");

const ROOT = path.resolve(__dirname, "..", "..");
const after = require(path.join(ROOT, "public", "js", "store_guided_after_sale.js"));
const guided = require(path.join(ROOT, "public", "js", "store_guided_orders.js"));

const asks = (more) =>
	Object.assign(
		{
			sales_order: "SO-7",
			line: "Does the customer come back about this order?",
			label: "Write down what the customer wants",
			wants: [
				{ key: "same", label: "Bring goods back and get the same again", next: "It then waits on the list.", press: "Write it down" },
				{ key: "warranty", label: "Have it repaired", next: "It makes a Warranty Claim.", press: "Make the Warranty Claim" },
				{ key: "words", label: "Something else", next: "Nobody is told by <b>this</b>.", press: "Write it down" },
			],
			lines: [
				{ key: "dn-1", title: "Drill", pieces: 2, note: "DN-1" },
				{ key: "dn-2", title: "Bulb", pieces: 1, note: "DN-1" },
			],
		},
		more
	);

// Frappe's dialog, as much of it as the window uses.
function screen() {
	const made = { calls: [], said: [], routes: [], reloads: 0 };
	made.frappe = {
		ui: {
			Dialog: function (options) {
				made.options = options;
				made.values = {};
				made.hidden = Object.fromEntries(options.fields.map((field) => [field.fieldname, field.hidden || 0]));
				this.set_df_property = (name, property, value) => (made[property][name] = value);
				const next = {};
				this.fields_dict = { next: { $wrapper: { html: (html) => (made.next = html) } } };
				this.get_value = (name) => made.values[name];
				this.get_primary_btn = () => ({ text: (words) => (made.button = words) });
				this.show = () => (made.shown = true);
				this.hide = () => (made.shown = false);
				return Object.assign(this, next);
			},
		},
		call: (options) => {
			made.calls.push([options.method, options.args]);
			options.callback({ message: made.answer });
		},
		msgprint: (words) => made.said.push(words),
		show_alert: () => {},
		set_route: (...route) => made.routes.push(route),
	};
	return made;
}

test("the light button stands under the order, and the window asks what is wanted before it names a press", () => {
	const html = guided.bottomHtml({ asks: asks(), also: [], others: [] }, { noQueue: true });
	assert.ok(html.includes("Write down what the customer wants"));
	assert.ok(!html.includes("primary"));
	assert.ok(!guided.bottomHtml({ also: [], others: [] }, { noQueue: true }).includes("customer"));

	const it = screen();
	after.open(asks(), { frappe: it.frappe, reload: () => (it.reloads += 1) });
	assert.equal(it.button, "Write it down");
	assert.equal(it.next, "");
	assert.deepEqual([it.hidden.line_0, it.hidden.line_1], [1, 1]);
	it.values.wants = "warranty";
	it.options.fields[0].onchange();
	assert.equal(it.button, "Make the Warranty Claim");
	assert.deepEqual([it.hidden.line_0, it.hidden.line_1], [0, 0]);
	it.values.wants = "words";
	it.options.fields[0].onchange();
	assert.ok(it.next.includes("Nobody is told by &lt;b&gt;this&lt;/b&gt;"));
	// How many is asked only where goods are named, and without Frappe's depends_on: with it the window
	// writes its boxes afresh just after one was left, and the first letters typed into the next were lost.
	assert.deepEqual([it.hidden.line_0, it.hidden.line_1], [1, 1]);
	assert.ok(it.options.fields.every((field) => !field.depends_on));
});

test("what was typed goes to the server once it can be right, and the page or the claim opens", () => {
	const it = screen();
	after.open(asks(), { frappe: it.frappe, reload: () => (it.reloads += 1) });
	it.options.primary_action({ wants: "same", words: "Bent" });
	it.options.primary_action({ wants: "same", words: "Bent", line_0: 3 });
	assert.deepEqual(it.said, ["Say which goods it is about: type how many.", "The customer has 2 of Drill. Type that many or fewer."]);
	assert.equal(it.calls.length, 0);

	it.answer = { open: null };
	it.options.primary_action({ wants: "same", words: "Bent", line_0: 1, line_1: 0 });
	assert.deepEqual(it.calls[0], [
		"cetech_commerce_bridge.guided.after_sale.about",
		{ sales_order: "SO-7", wants: "same", words: "Bent", lines: '{"dn-1":1}' },
	]);
	assert.equal(it.reloads, 1);
	assert.equal(it.shown, false);
	it.answer = { open: { doctype: "Warranty Claim", name: "SER-1" } };
	it.options.primary_action({ wants: "warranty", words: "Bent", line_1: 1 });
	assert.deepEqual(it.routes, [["Form", "Warranty Claim", "SER-1"]]);
	// Words alone need no count.
	assert.equal(after.missing(asks(), { wants: "words" }), null);
});

test("one piece of one product needs no count typed", () => {
	const it = screen();
	after.open(asks({ lines: [{ key: "dn-2", title: "Bulb", pieces: 1, note: "DN-1" }] }), { frappe: it.frappe });
	assert.equal(it.options.fields[1].default, 1);
	const two = screen();
	after.open(asks(), { frappe: two.frappe });
	assert.deepEqual(two.options.fields.slice(1, 3).map((field) => field.default), [0, 0]);
});

test("the broken pieces of a return get a row of their own, below nothing as ERPNext counts a return", () => {
	const rows = [
		{ item_code: "DRILL", qty: -3, conversion_factor: 2, uom: "Pair", stock_uom: "Nos", warehouse: "Shelf", dn_detail: "dn-1", against_sales_order: "SO-7", rate: 5 },
		{ item_code: "BULB", qty: -1, warehouse: "Shelf" },
		{ item_code: "ROPE", qty: -2, warehouse: "Shelf" },
	];
	const found = after.split(rows, [1, 1, 0], "Broken");
	assert.deepEqual(found.added, [
		{ qty: -1, stock_qty: -2, warehouse: "Broken", item_code: "DRILL", uom: "Pair", stock_uom: "Nos", conversion_factor: 2, rate: 5, against_sales_order: "SO-7", dn_detail: "dn-1" },
	]);
	assert.deepEqual(
		found.changed.map((one) => [one.row.item_code, one.field, one.value]),
		[
			["DRILL", "qty", -2],
			["BULB", "warehouse", "Broken"],
		]
	);
	assert.deepEqual(after.split(rows, [0, 0, 0], "Broken"), { changed: [], added: [] });
});

test("a broken piece with a serial number takes its number along", () => {
	globalThis.storeGuidedNumbers = { numbersOf: (row) => String(row.serial_no || "").split("\n").filter(Boolean) };
	try {
		const found = after.split([{ item_code: "SAW", qty: -2, serial_no: "A\nB", warehouse: "Shelf" }], [["B"]], "Broken");
		assert.deepEqual(found.changed.map((one) => [one.field, one.value]), [["serial_no", "A"], ["qty", -1]]);
		assert.equal(found.added[0].serial_no, "B");
	} finally {
		delete globalThis.storeGuidedNumbers;
	}
});

test("the names the window and the server use for the goods answers are the same", () => {
	const python = fs.readFileSync(path.join(ROOT, "guided", "after_sale.py"), "utf8");
	const script = fs.readFileSync(path.join(ROOT, "public", "js", "store_guided_after_sale.js"), "utf8");
	const named = JSON.parse(script.match(/const NAMES_GOODS = (\[[^\]]+\])/)[1]);
	assert.match(python, /NAMES_GOODS = \(\*GOODS, WARRANTY\)/);
	assert.match(python, /CANCEL, MONEY, SAME, OTHER = "cancel", "money", "same", "other"/);
	assert.deepEqual(named, ["money", "same", "other", "warranty"]);
});
