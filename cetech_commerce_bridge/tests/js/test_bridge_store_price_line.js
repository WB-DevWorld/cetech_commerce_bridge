const test = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");

const ROOT = path.resolve(__dirname, "..", "..");
const FOLDER = path.join(ROOT, "commerce_bridge", "doctype", "bridge_store_price_line");
const line = require(path.join(FOLDER, "bridge_store_price_line.js"));
const meta = JSON.parse(fs.readFileSync(path.join(FOLDER, "bridge_store_price_line.json"), "utf8"));

test("Up to Quantity 0 reads as no upper limit, and a number as itself (Q.3)", () => {
	assert.equal(line.upToWords(0), "No upper limit");
	assert.equal(line.upToWords(null), "No upper limit");
	assert.equal(line.upToWords(9), null);
});

test("the page's Up to Quantity box is given the words, and a number keeps Frappe's own format", () => {
	const field = {};
	const frappe = {
		meta: { docfield_map: { "Bridge Store Price Line": { to_quantity: field } } },
		form: { formatters: { Float: (value) => `<div>${value}</div>` } },
	};
	line.mount(frappe);
	assert.equal(field.formatter(0, field, {}, {}), "No upper limit");
	assert.equal(field.formatter(9, field, {}, {}), "<div>9</div>");
});

test("a line with no quantities shows neither quantity box", () => {
	const field = (name) => meta.fields.find((row) => row.fieldname === name);
	for (const name of ["from_quantity", "to_quantity"]) {
		assert.equal(field(name).depends_on, "eval:doc.from_quantity || doc.to_quantity");
	}
});

test("the line under Up to Quantity says what no upper limit means, and only where the box says it", () => {
	// The review of 0.13.1: the record type's own help stood under every Up to Quantity, under 9 too.
	const field = meta.fields.find((row) => row.fieldname === "to_quantity");
	assert.ok(!field.description, "no help of its own: the page sets it");
	assert.equal(line.upToHelp(0), "No upper limit: the quantity price holds however many are bought.");
	assert.equal(line.upToHelp(null), line.NO_UPPER_LIMIT_HELP);
	assert.equal(line.upToHelp(9), "");
	assert.ok(!/0 means/.test(line.NO_UPPER_LIMIT_HELP));
	const set = [];
	const page = (to_quantity) => ({
		doc: { to_quantity: to_quantity },
		set_df_property: (fieldname, property, value) => set.push([fieldname, property, value]),
	});
	line.showHelp(page(0));
	line.showHelp(page(9));
	assert.deepEqual(set, [
		["to_quantity", "description", "No upper limit: the quantity price holds however many are bought."],
		["to_quantity", "description", ""],
	]);
	// A page without the call (a list, a print) is left alone.
	line.showHelp({ doc: { to_quantity: 0 } });
	line.showHelp(null);
});
