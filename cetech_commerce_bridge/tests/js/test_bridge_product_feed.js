const test = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");

global.frappe = { ui: { form: { on() {} } } };

const DOCTYPE_DIR = path.resolve(__dirname, "..", "..", "commerce_bridge", "doctype", "bridge_product_feed");
const page = require(path.join(DOCTYPE_DIR, "bridge_product_feed.js"));
const meta = JSON.parse(fs.readFileSync(path.join(DOCTYPE_DIR, "bridge_product_feed.json"), "utf8"));
const results = meta.fields.find((field) => field.fieldname === "check_result").options.split("\n");

test("every result of the check has a line and a colour", () => {
	for (const result of results) {
		assert.ok(page.TEXT[result], result);
		assert.ok(page.COLOUR[result], result);
	}
});

test("a feed never made says so, says nothing is sent, and offers the button", () => {
	const view = page.describe({ name: "abc", check_result: "Not Made Yet" }, true);
	assert.match(view.text, /Nothing is sent to Google/);
	assert.deepEqual(view.buttons, ["make"]);
});

test("a file with problems says it was saved all the same", () => {
	const view = page.describe({ name: "abc", check_result: "Has Problems" }, true);
	assert.equal(view.colour, "orange");
	assert.match(view.text, /saved all the same/);
});

test("the button is only for someone who may make the file, and not on unsaved changes", () => {
	assert.deepEqual(page.describe({ check_result: "Not Made Yet" }, false).buttons, []);
	assert.deepEqual(page.describe({ check_result: "Not Made Yet", __unsaved: 1 }, true).buttons, []);
	assert.deepEqual(page.describe({ check_result: "Not Made Yet", __islocal: 1 }, true).buttons, []);
});

test("the counts the server sends back read with words that agree with them", () => {
	assert.equal(
		page.summary({ items_in: 1, items_with_problems: 0, items_left_out: 1 }),
		"1 item is in the file, 1 listing was left out."
	);
	assert.equal(
		page.summary({ items_in: 12, items_with_problems: 2, items_left_out: 0 }),
		"12 items are in the file, 2 have problems, 0 listings were left out."
	);
	assert.equal(
		page.summary({ items_in: 3, items_with_problems: 1, items_left_out: 4 }),
		"3 items are in the file, 1 has problems, 4 listings were left out."
	);
});

test("the price list box offers selling price lists only", () => {
	assert.deepEqual(page.price_list_query(), { filters: { selling: 1, enabled: 1 } });
});

test("the button calls the server's one way to make the file", () => {
	assert.equal(page.METHOD, "cetech_commerce_bridge.google_feed.feed.make_feed_file");
});
