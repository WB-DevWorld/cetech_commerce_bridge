const test = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");

global.frappe = { ui: { form: { on() {} } } };

const ROOT = path.resolve(__dirname, "..", "..");
const page = require(path.join(ROOT, "public", "js", "store_connection_prices.js"));
const meta = JSON.parse(
	fs.readFileSync(
		path.join(ROOT, "commerce_bridge", "doctype", "bridge_store_connection", "bridge_store_connection.json"),
		"utf8"
	)
);

test("a manager is offered reading the groups and the rules; sending only when it is ticked", () => {
	assert.deepEqual(page.buttons({ name: "s" }, ["PIM Manager"]), ["read_groups", "read_rules"]);
	assert.deepEqual(page.buttons({ name: "s", send_group_prices: 1 }, ["System Manager"]), [
		"read_groups",
		"read_rules",
		"send_group_prices",
	]);
});

test("a Sales Manager may read the rules and nothing more; others get nothing", () => {
	assert.deepEqual(page.buttons({ name: "s", send_group_prices: 1 }, ["Sales Manager"]), ["read_rules"]);
	assert.deepEqual(page.buttons({ name: "s" }, ["PIM Editor"]), []);
});

test("nothing is offered on a new or unsaved connection", () => {
	assert.deepEqual(page.buttons({ __islocal: 1 }, ["System Manager"]), []);
	assert.deepEqual(page.buttons({ __unsaved: 1 }, ["System Manager"]), []);
});

test("the count of groups found agrees with its words", () => {
	assert.equal(page.groups_found({ groups: 1, new: 1, gone: 0, names_read: true }), "1 group found at the store, 1 new.");
	assert.equal(
		page.groups_found({ groups: 8, new: 0, gone: 2, names_read: false }),
		"8 groups found at the store, 2 no longer at the store. The store did not show the groups' names."
	);
});

test("every switch of the new section starts off, and the section is the last on the form", () => {
	for (const name of ["send_group_prices", "read_customer_groups"]) {
		assert.equal(meta.fields.find((field) => field.fieldname === name).default, "0", name);
	}
	const order = meta.field_order;
	assert.ok(order.indexOf("wholesale_section") > order.indexOf("orders_section"));
});
