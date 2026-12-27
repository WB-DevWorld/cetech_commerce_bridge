// Copyright (c) 2026, CETECH Ghana
// License: MIT. See license.txt

const assert = require("node:assert/strict");
const test = require("node:test");

const till = require("../../public/js/store_till_numbers.js");

const words = (text, values = []) => text.replace(/\{(\d)\}/g, (_, at) => values[at]);

function atTill({ items = [], refused = null, reads = [], makes = { serial_no: "N-9" } } = {}) {
	const went = [];
	const cartSays = () => went.filter((one) => one.startsWith("says ")).at(-1);
	const said = { remove: () => went.push("says nothing"), after: (html) => went.push(`says ${html.replace(/<[^>]*>/g, "")}`), append: (html) => went.push(`piece ${html.replace(/<[^>]*>/g, "")}`) };
	const pos = {
		frm: { doc: { items } },
		settings: { warehouse: "Shelf" },
		cart: { $component: { find: () => said }, get_cart_item: () => ({ find: () => said }), update_item_html: () => "drawn", toggle_checkout_btn: (show) => went.push(`checkout ${show}`) },
		item_details: { get_form_fields: () => ["qty", "serial_no", "batch_no"], make_batch_selection_btn: () => "another batch" },
		on_cart_update: async () => (went.push("in the cart"), makes),
		save_and_checkout: () => (went.push("the money"), "paid"),
	};
	const root = {
		cur_pos: pos,
		__: words,
		document: { addEventListener: (event) => went.push(`listens ${event}`) },
		frappe: {
			call: async ({ args }) => (went.push(`asks ${args.number} ${args.warehouse}`), { message: refused }),
			get_route: () => ["point-of-sale"],
			model: { can_read: (doctype) => reads.includes(doctype), can_select: () => false },
			utils: { escape_html: (say) => say, play_sound: () => {} },
		},
	};
	till.pressed(root);
	return { root, pos, went, cartSays };
}

const scan = (number) => ({ field: "qty", value: "+1", item: { item_code: "DRILL", serial_no: number } });

test("a number that is in the cart already is not counted twice", async () => {
	const it = atTill({ items: [{ item_code: "DRILL", serial_no: "N-1\nN-2" }] });
	assert.equal(await it.pos.on_cart_update(scan("N-2")), undefined);
	assert.ok(!it.went.includes("in the cart"));
	assert.match(it.cartSays(), /N-2 is in the cart already/);
});

test("a number that was sold is said at the scan, and a good one goes in without a word", async () => {
	const sold = atTill({ refused: "N-3 was sold already, the books say." });
	await sold.pos.on_cart_update(scan("N-3"));
	assert.ok(!sold.went.includes("in the cart"));
	assert.match(sold.cartSays(), /N-3 was sold already/);
	const good = atTill();
	await good.pos.on_cart_update(scan("N-4"));
	assert.ok(good.went.includes("asks N-4 Shelf") && good.went.includes("in the cart"));
	assert.equal(good.cartSays(), "says nothing");
});

test("a number ERPNext chose is held against the piece, and goods without numbers ask nothing", async () => {
	const chosen = atTill();
	await chosen.pos.on_cart_update(scan(undefined));
	assert.match(chosen.cartSays(), /Is N-9 on this piece\?/);
	const plain = atTill({ makes: { item_code: "SOAP" } });
	await plain.pos.on_cart_update(scan(undefined));
	assert.equal(plain.cartSays(), "says nothing");
	assert.ok(!plain.went.some((one) => one.startsWith("asks")), "no question to the server for ordinary goods");
	await plain.pos.on_cart_update({ field: "qty", value: 3, item: {} });
	assert.equal(plain.went.filter((one) => one === "in the cart").length, 2, "a typed quantity is ERPNext's");
});

test("the line in the cart names its piece", () => {
	assert.equal(till.pieceOf({ serial_no: "N-1" }, words), "Serial number N-1");
	assert.equal(till.pieceOf({ serial_no: "N-1\n N-2 \n" }, words), "Serial numbers N-1, N-2");
	assert.equal(till.pieceOf({ batch_no: "LOT-A" }, words), "Batch LOT-A");
	assert.equal(till.pieceOf({}, words), "");
	const it = atTill({ items: [{ name: "r1", batch_no: "LOT-A" }, { name: "r2" }] });
	assert.equal(it.pos.cart.update_item_html({ name: "r1" }), "drawn");
	it.pos.cart.update_item_html({ name: "r2" });
	it.pos.cart.update_item_html({ name: "r1" }, true);
	assert.deepEqual(it.went.filter((one) => one.startsWith("piece")), ["piece Batch LOT-A"]);
});

test("Checkout asks for a missing number before the money, and only then", async () => {
	const row = { item_name: "Drill", has_serial_no: 1, serial_no: "N-1", qty: 2 };
	const it = atTill({ items: [row] });
	assert.equal(it.pos.save_and_checkout(), undefined);
	assert.match(it.cartSays(), /Drill: 1 of 2 pieces have a serial number\./);
	await new Promise((resolve) => setTimeout(resolve, 320));
	assert.ok(it.went.includes("checkout true"), "the dark button is there again");
	row.qty = 1;
	assert.equal(it.pos.save_and_checkout(), "paid");
	row.serial_no = "N-1\nN-2";
	assert.match(till.missing({ items: [row] }, words), /more serial numbers than pieces/);
	assert.equal(till.missing({ items: [row], is_return: 1 }, words), "", "a return has its own page");
	assert.equal(till.missing({ items: [{ item_name: "Drill", has_serial_no: 1, qty: 2 }] }, words), "", "ERPNext picks them all");
});

test("the batch box is there for whoever may read batches, and guarded once", () => {
	const cashier = atTill().pos.item_details;
	assert.deepEqual(cashier.get_form_fields({}), ["qty", "serial_no"]);
	assert.equal(cashier.make_batch_selection_btn({}), undefined);
	const it = atTill({ reads: ["Batch"] });
	assert.deepEqual(it.pos.item_details.get_form_fields({}), ["qty", "serial_no", "batch_no"]);
	assert.equal(it.pos.item_details.make_batch_selection_btn({}), "another batch");
	const once = it.pos.on_cart_update;
	till.pressed(it.root);
	assert.equal(it.pos.on_cart_update, once);
});

test("it listens before a press or a scan, and on no other page", () => {
	const it = atTill();
	till.wire(it.root);
	assert.deepEqual(it.went.slice(-2), ["listens click", "listens keydown"]);
	it.root.frappe.get_route = () => ["List"];
	assert.equal(till.pressed(it.root), false);
});
