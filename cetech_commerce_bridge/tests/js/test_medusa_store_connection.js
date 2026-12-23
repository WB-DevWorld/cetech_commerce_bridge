const test = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");

// The page of a Medusa store's connection: its own server methods, and nothing of WooCommerce's.
global.frappe = global.frappe || { ui: { form: { on: () => {} } } };

const DOCTYPE_DIR = path.resolve(__dirname, "..", "..", "commerce_bridge", "doctype", "bridge_store_connection");
const page = require(path.join(DOCTYPE_DIR, "bridge_store_connection.js"));
const meta = JSON.parse(fs.readFileSync(path.join(DOCTYPE_DIR, "bridge_store_connection.json"), "utf8"));

test("a Medusa store's buttons call the Medusa folder, and only reading and orders and stock are offered", () => {
	const doc = { store_kind: "medusa", last_test_result: "Works" };
	assert.ok(page.is_medusa(doc));
	assert.deepEqual(page.describe(doc, true).buttons, ["test", "orders_and_stock"]);
	for (const method of Object.values(page.methods_for(doc))) {
		assert.match(method, /^cetech_commerce_bridge\.medusa\./);
	}
	assert.equal(page.methods_for(doc).test, "cetech_commerce_bridge.medusa.connection.test_connection");
});

test("a WooCommerce store keeps its own buttons and methods", () => {
	const doc = { store_kind: "woocommerce", last_test_result: "Works" };
	assert.ok(!page.is_medusa(doc));
	assert.deepEqual(page.describe(doc, true).buttons, ["test", "import", "check_again"]);
	assert.equal(page.methods_for(doc).test, page.METHOD);
	for (const method of Object.values(page.methods_for(doc))) {
		assert.match(method, /^cetech_commerce_bridge\.woocommerce\./);
	}
	// A connection with no kind yet is taken as a WooCommerce store, as before.
	assert.equal(page.methods_for({}).test, page.METHOD);
});

test("nothing is offered before a save, or to someone who may not test", () => {
	assert.deepEqual(page.describe({ store_kind: "medusa", __unsaved: 1 }, true).buttons, []);
	assert.deepEqual(page.describe({ store_kind: "medusa" }, false).buttons, []);
});

test("the Medusa key is a password box, shown only for a Medusa store, and kept quiet", () => {
	const field = meta.fields.find((row) => row.fieldname === "medusa_secret_key");
	assert.equal(field.fieldtype, "Password");
	assert.match(field.depends_on, /medusa/);
	assert.ok(page.KEY_FIELDS.includes("medusa_secret_key"));
	for (const name of ["consumer_key", "consumer_secret"]) {
		assert.match(meta.fields.find((row) => row.fieldname === name).depends_on, /!=\s*'medusa'/);
	}
});

test("a Medusa store sends its products through its own folder, and its Products section is its alone", () => {
	const doc = { store_kind: "medusa", last_test_result: "Works" };
	assert.equal(page.methods_for(doc).send_products_now, "cetech_commerce_bridge.medusa.products.send_products_now");
	assert.equal(page.methods_for({ store_kind: "woocommerce" }).send_products_now, undefined);
	const field = (name) => meta.fields.find((row) => row.fieldname === name);
	assert.equal(field("products_section").depends_on, "eval:doc.store_kind=='medusa'");
	assert.equal(field("send_products").default, "0");
	assert.equal(field("publish_new_products").default, "0");
	assert.equal(field("medusa_surfaces").options, "Bridge Medusa Surface");
	assert.ok(field("last_products_note").read_only);
});

test("a Medusa store is compared through its own folder, and the note is read only", () => {
	assert.equal(
		page.methods_for({ store_kind: "medusa" }).compare_now,
		"cetech_commerce_bridge.medusa.comparison.compare_now"
	);
	const note = meta.fields.find((row) => row.fieldname === "last_compared_note");
	assert.ok(note.read_only);
	assert.ok(meta.field_order.includes("last_compared_note"));
});

test("a Medusa store sends each company's tax lines through its own folder, off until ticked", () => {
	const doc = { store_kind: "medusa", last_test_result: "Works" };
	assert.equal(page.methods_for(doc).send_tax_lines_now, "cetech_commerce_bridge.medusa.tax_lines.send_tax_lines_now");
	assert.equal(page.methods_for({ store_kind: "woocommerce" }).send_tax_lines_now, undefined);
	const field = (name) => meta.fields.find((row) => row.fieldname === name);
	assert.equal(field("send_tax_lines").default, "0");
	assert.ok(field("last_tax_lines_on").read_only);
	assert.ok(field("last_tax_lines_note").read_only);
});
