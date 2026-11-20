const test = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");

global.frappe = { ui: { form: { on() {} } } };

const DOCTYPE_DIR = path.resolve(__dirname, "..", "..", "commerce_bridge", "doctype", "bridge_store_order");
const page = require(path.join(DOCTYPE_DIR, "bridge_store_order.js"));
const meta = JSON.parse(fs.readFileSync(path.join(DOCTYPE_DIR, "bridge_store_order.json"), "utf8"));
const states = meta.fields.find((field) => field.fieldname === "intake_state").options.split("\n");

test("every state has a line and a colour", () => {
	for (const state of states) {
		assert.ok(page.TEXT[state], state);
		assert.ok(page.COLOUR[state], state);
	}
});

test("an order whose payment needs checking says so, and offers the button to a Sales Manager only", () => {
	const doc = { intake_state: "Needs a Person", payment_problem: 1 };
	const view = page.describe(doc, true);
	assert.match(view.text, /Paystack/);
	assert.deepEqual(view.buttons, ["accept_payment"]);
	assert.deepEqual(page.describe(doc, false).buttons, []);
});

test("an order with nothing to check about its payment offers no button", () => {
	assert.deepEqual(page.describe({ intake_state: "Needs a Person", payment_problem: 0 }, true).buttons, []);
	assert.deepEqual(page.describe({ intake_state: "Made" }, true).buttons, []);
});
