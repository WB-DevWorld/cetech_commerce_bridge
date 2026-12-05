const test = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");

// What the page tells Frappe to do on each record type's events, kept to be called here.
const handlers = {};
global.frappe = {
	ui: { form: { on: (doctype, events) => Object.assign((handlers[doctype] = handlers[doctype] || {}), events) } },
};

const DOCTYPE_DIR = path.resolve(__dirname, "..", "..", "commerce_bridge", "doctype", "bridge_store_connection");
const page = require(path.join(DOCTYPE_DIR, "bridge_store_connection.js"));
const meta = JSON.parse(fs.readFileSync(path.join(DOCTYPE_DIR, "bridge_store_connection.json"), "utf8"));
const results = meta.fields.find((field) => field.fieldname === "last_test_result").options.split("\n");

test("every result has a line and a colour", () => {
	for (const result of results) {
		assert.ok(page.TEXT[result], result);
		assert.ok(page.COLOUR[result], result);
	}
});

test("a connection never tested says so, and offers the test", () => {
	const view = page.describe({ last_test_result: "Not Tested" }, true);
	assert.match(view.text, /only reads/);
	assert.deepEqual(view.buttons, ["test", "check_again"]);
});

test("the test is offered only to someone who may test, and not on unsaved changes", () => {
	assert.deepEqual(page.describe({ last_test_result: "Works" }, false).buttons, []);
	assert.deepEqual(page.describe({ last_test_result: "Works", __unsaved: 1 }, true).buttons, []);
});

test("the key fields are password fields", () => {
	for (const name of ["consumer_key", "consumer_secret"]) {
		assert.equal(meta.fields.find((field) => field.fieldname === name).fieldtype, "Password");
	}
});

test("the key boxes have no strength meter, so nothing typed is sent to be rated", () => {
	const calls = [];
	const hidden = [];
	const control = (name) => ({
		disable_password_checks() {
			calls.push(name);
		},
		indicator: { addClass: (cls) => hidden.push(`${name}:${cls}`) },
	});
	page.quiet_key_fields({ fields_dict: { consumer_key: control("consumer_key"), consumer_secret: control("consumer_secret") } });
	assert.deepEqual(calls, ["consumer_key", "consumer_secret"]);
	assert.deepEqual(hidden, ["consumer_key:hidden", "consumer_secret:hidden"]);
	assert.deepEqual(page.KEY_FIELDS, ["consumer_key", "consumer_secret"]);
});

test("the Delivery Engine tick's help says which ERPNext role makes the Delivery Note", () => {
	// Check of 30 Nov 2026, wording 4: a Sales Manager alone may not make Delivery Notes in ERPNext.
	const help = meta.fields.find((field) => field.fieldname === "keep_delivery_details").description;
	assert.match(help, /Sales User or Stock User role/);
	assert.doesNotMatch(help, /a Sales Manager can make/);
});

test("a test with no key is not called reached or refused, and says who enters the key", () => {
	// The staff guide's walk of 30 Nov 2026: Result Refused, and "The last test reached the store,
	// but the store said no", when no key had been entered and nothing was asked of the store.
	assert.ok(results.includes("No Key"));
	const view = page.describe({ last_test_result: "No Key" }, true);
	assert.doesNotMatch(view.text, /reached|said no/);
	assert.match(view.text, /No key has been entered/);
	assert.match(view.text, /A System Manager enters the store's key/);
	assert.deepEqual(view.buttons, ["test", "check_again"]);
});

test("a connection with no key held does not speak of the key it holds", () => {
	// The re-run of 4 Dec 2026: "This connection has not been tried with the key it holds." with no key.
	const none = page.describe({ last_test_result: "Not Tested", __onload: { key_held: false } }, true);
	assert.equal(none.text, page.NO_KEY_YET);
	assert.match(none.text, /^No key has been entered for this store yet, so the connection has not been tested\./);
	assert.doesNotMatch(none.text, /the key it holds/);
	assert.equal(none.colour, "orange");
	assert.deepEqual(none.buttons, ["test", "check_again"]);
	const held = page.describe({ last_test_result: "Not Tested", __onload: { key_held: true } }, true);
	assert.match(held.text, /has not been tried with the key it holds/);
	// Once tested, the result says it: No Key, Works and the rest are unchanged.
	assert.equal(page.describe({ last_test_result: "Works", __onload: { key_held: false } }, true).text, page.TEXT.Works);
});

test("every line about entering the key says it one way, the way the page shows it", () => {
	// The check of 0.13.1 on screen: "enters ... under The Store's Key and saves" here, "pastes the
	// store's key into the Store Connection" in the answers of other buttons.
	const one = "A System Manager enters the store's key under The Store's Key on the Store Connection and saves, then presses Test the connection.";
	const section = meta.fields.find((field) => field.fieldname === "key_section");
	assert.equal(section.label, "The Store's Key");
	for (const text of [page.TEXT["No Key"], page.NO_KEY_YET]) {
		assert.ok(text.includes(one), text);
		assert.doesNotMatch(text, /pastes/);
	}
});

test("the price list boxes offer selling lists only, and the group table no headings of the tree (W.8, W.9)", () => {
	const queries = {};
	page.set_queries({
		set_query(fieldname, table, get) {
			const key = typeof table === "string" ? `${table}.${fieldname}` : fieldname;
			queries[key] = (typeof table === "function" ? table : get)().filters;
		},
	});
	for (const name of ["store_price_list", "sale_price_list", "order_price_list", "b2bking_groups.price_list"]) {
		assert.deepEqual(queries[name], { selling: 1, enabled: 1 }, name);
	}
	assert.deepEqual(queries["b2bking_groups.customer_group"], { is_group: 0 });
});

test("a reader who may not change the connection is told who chooses the market (M.10)", () => {
	const set = {};
	const form = (write) => ({
		perm: [{ read: 1, write: write }],
		set_df_property: (name, what, value) => (set[`${write}.${name}.${what}`] = value),
	});
	page.say_who_chooses_the_market(form(0));
	page.say_who_chooses_the_market(form(1));
	assert.deepEqual(set, {
		"0.market.description": "The market this store sells in. Only a System Manager chooses or changes it: ask one if it should change.",
	});
});

test("a row added by hand to the group table starts with no Customer Group and no price list", () => {
	// Frappe's page fills a new row's empty boxes from the site's defaults and the person's own
	// (Selling Settings' Default Customer Group: Individual on the pilot). Only a person pairs a group.
	const row = { doctype: "Bridge B2BKing Group", name: "new-row-1", customer_group: "Individual", price_list: "Wholesale" };
	global.frappe.get_doc = (doctype, name) => (doctype === row.doctype && name === row.name ? row : undefined);
	try {
		handlers["Bridge B2BKing Group"].b2bking_groups_add({}, row.doctype, row.name);
	} finally {
		delete global.frappe.get_doc;
	}
	assert.equal(row.customer_group, null);
	assert.equal(row.price_list, null);
	assert.deepEqual(page.GROUP_BOXES_LEFT_EMPTY, ["customer_group", "price_list"]);
});
