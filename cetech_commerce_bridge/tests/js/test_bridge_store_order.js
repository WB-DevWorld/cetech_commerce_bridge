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
	assert.deepEqual(view.buttons, ["accept_payment", "deal_with"]);
	assert.deepEqual(page.describe(doc, false).buttons, []);
});

test("an order with nothing to check about its payment offers no payment button", () => {
	assert.deepEqual(page.describe({ intake_state: "Needs a Person", payment_problem: 0 }, true).buttons, [
		"make",
		"deal_with",
	]);
	assert.deepEqual(page.describe({ intake_state: "Made" }, true).buttons, []);
});

test("an order that waits for a person offers Dealt With by Hand to a Sales Manager only", () => {
	const doc = { intake_state: "Needs a Person", payment_problem: 0 };
	assert.match(page.describe(doc, true).text, /Dealt With by Hand/);
	assert.deepEqual(page.describe(doc, false).buttons, []);
	for (const state of ["Waiting", "Made", "Dealt With by Hand", "Not for ERPNext"]) {
		assert.ok(!page.describe({ intake_state: state }, true).buttons.includes("deal_with"), state);
	}
});

test("its draft can be made from its page only when none exists and no payment waits to be checked", () => {
	assert.ok(page.describe({ intake_state: "Waiting" }, true).buttons.includes("make"));
	assert.match(page.describe({ intake_state: "Needs a Person" }, true).text, /Make its draft Sales Order/);
	for (const doc of [
		{ intake_state: "Waiting" },
		{ intake_state: "Needs a Person", sales_order: "SO-1" },
		{ intake_state: "Needs a Person", payment_problem: 1 },
		{ intake_state: "Made", sales_order: "SO-1" },
		{ intake_state: "Dealt With by Hand" },
		{ intake_state: "Not for ERPNext" },
	]) {
		const offered = page.describe(doc, true).buttons.includes("make");
		const expected = doc.intake_state === "Waiting" && !doc.sales_order;
		assert.equal(offered, expected, JSON.stringify(doc));
	}
	assert.ok(!page.describe({ intake_state: "Waiting" }, false).buttons.includes("make"));
});

test("Make its draft Delivery Note is offered only where the Delivery Engine's details are kept, to a Sales Manager", () => {
	const made = { intake_state: "Made", sales_order: "SO-1", de_record: "Read, version 2" };
	assert.ok(page.describe(made, true).buttons.includes("delivery_note"));
	assert.match(page.describe(made, true).text, /Make its draft Delivery Note/);
	assert.ok(!page.describe(made, false).buttons.includes("delivery_note"));
	for (const doc of [
		{ intake_state: "Made", sales_order: "SO-1" },
		{ intake_state: "Waiting", de_record: "Read" },
		{ intake_state: "Needs a Person", sales_order: "SO-1", de_record: "Read" },
		{ intake_state: "Not for ERPNext", de_record: "None for this order" },
	]) {
		assert.ok(!page.describe(doc, true).buttons.includes("delivery_note"), JSON.stringify(doc));
	}
	const dealt = { intake_state: "Dealt With by Hand", sales_order: "SO-2", de_record: "None for this order" };
	assert.ok(page.describe(dealt, true).buttons.includes("delivery_note"));
	assert.doesNotMatch(page.describe(dealt, true).text, /Make its draft Delivery Note/);
	// Once a draft is made, the line stops repeating itself; the button stays for a second delivery.
	const noted = { ...made, delivery_note: "DN-1" };
	assert.doesNotMatch(page.describe(noted, true).text, /Make its draft Delivery Note/);
	assert.ok(page.describe(noted, true).buttons.includes("delivery_note"));
});

test("the Delivery Note button calls the store app's own method and says what was made", () => {
	assert.equal(page.DELIVERY_NOTE, "cetech_commerce_bridge.woocommerce.delivery.make_delivery_note");
	assert.equal(
		page.deliveryNoteMessage({ name: "MAT-DN-0001", made: true }),
		"Draft Delivery Note MAT-DN-0001 made. Check it and submit it."
	);
	assert.match(page.deliveryNoteMessage({ name: "MAT-DN-0001", made: false }), /already made for this order/);
});

test("the delivery fields are on the page, read only", () => {
	for (const name of [
		"de_record",
		"de_fulfilment",
		"de_delivery_option",
		"de_estimate",
		"de_charge",
		"de_area",
		"de_zone",
		"de_cash_on_delivery",
		"de_pickup_location",
		"de_shipment",
		"delivery_note",
		"store_told_change",
	]) {
		const field = meta.fields.find((row) => row.fieldname === name);
		assert.ok(field, name);
		assert.equal(field.read_only, 1, name);
	}
});
