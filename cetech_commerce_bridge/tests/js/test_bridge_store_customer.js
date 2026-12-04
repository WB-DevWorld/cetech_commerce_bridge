const test = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");

const FOLDER = path.resolve(__dirname, "..", "..", "commerce_bridge", "doctype", "bridge_store_customer");
const customer = require(path.join(FOLDER, "bridge_store_customer.js"));
const meta = JSON.parse(fs.readFileSync(path.join(FOLDER, "bridge_store_customer.json"), "utf8"));

test("the B2BKing group shows by name with its number, as the server sends it", () => {
	const doc = { b2bking_group: 49242, __onload: { b2bking_group_label: "Wholesaler (49242)" } };
	assert.equal(customer.groupWords(49242, doc), "Wholesaler (49242)");
	assert.equal(customer.groupWords(49242, {}), "49242");
	const field = {};
	customer.mount({ meta: { docfield_map: { "Bridge Store Customer": { b2bking_group: field } } } });
	assert.equal(field.formatter(49242, field, {}, doc), "Wholesaler (49242)");
	const help = meta.fields.find((row) => row.fieldname === "b2bking_group").description;
	assert.ok(/by its name there with its number/.test(help), help);
});
