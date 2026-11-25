const test = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");

global.frappe = { listview_settings: {} };

const APP_DIR = path.resolve(__dirname, "..", "..");
const list = require(path.join(APP_DIR, "commerce_bridge", "doctype", "bridge_store_order", "bridge_store_order_list.js"));

test("the list of store orders is set up for Frappe", () => {
	assert.equal(typeof global.frappe.listview_settings["Bridge Store Order"].onload, "function");
});

test("Dealt With by Hand is offered to a Sales Manager or System Manager only", () => {
	assert.ok(list.offered("manager@example.com", ["Sales Manager"]));
	assert.ok(list.offered("admin@example.com", ["System Manager", "Sales User"]));
	assert.ok(list.offered("Administrator", []));
	assert.ok(!list.offered("clerk@example.com", ["Sales User"]));
	assert.ok(!list.offered("pim@example.com", ["PIM Manager"]));
	assert.ok(!list.offered("nobody@example.com", undefined));
});

test("the list adds the action only for those it is offered to", () => {
	const added = [];
	const listview = { page: { add_actions_menu_item: (label) => added.push(label) } };
	global.frappe.session = { user: "clerk@example.com" };
	global.frappe.user_roles = ["Sales User"];
	list.mount(listview);
	assert.deepEqual(added, []);
	global.frappe.user_roles = ["Sales Manager"];
	list.mount(listview);
	assert.deepEqual(added, ["Dealt With by Hand"]);
});

test("the message says how many were marked and how many were left, in words", () => {
	assert.equal(
		list.summary({ marked: 12, skipped: 3 }),
		"Marked as dealt with: 12. Left as they were, because they did not wait for a person: 3."
	);
	assert.equal(
		list.summary({ marked: 0, skipped: 0 }),
		"Marked as dealt with: 0. Left as they were, because they did not wait for a person: 0."
	);
});

test("the question says how many are ticked, and that the others are left", () => {
	assert.equal(list.asking(1), "This note goes on the store order ticked. If it does not wait for a person, it is left as it was.");
	assert.equal(list.asking(40), "This note goes on the 40 store orders ticked. Any that do not wait for a person are left as they were.");
});

test("more than the most at once is refused before the question, with the same limit as the store app", () => {
	assert.equal(list.tooMany(list.MOST_AT_ONCE), null);
	assert.equal(
		list.tooMany(2500),
		"2500 store orders are ticked. At most 500 can be marked at once: tick fewer, and mark the rest after."
	);
	const orders = fs.readFileSync(path.join(APP_DIR, "woocommerce", "orders.py"), "utf8");
	assert.match(orders, new RegExp("^MOST_DEALT_WITH_AT_ONCE = " + list.MOST_AT_ONCE + "$", "m"));
	assert.ok(orders.includes("At most {1} can be marked at once: tick fewer, and mark the rest after."));
});

test("the action calls the store app's own method", () => {
	assert.equal(list.DEAL_WITH_MANY, "cetech_commerce_bridge.woocommerce.orders.deal_with_many");
	assert.match(fs.readFileSync(path.join(APP_DIR, "woocommerce", "orders.py"), "utf8"), /^def deal_with_many\(names, note\):$/m);
});
