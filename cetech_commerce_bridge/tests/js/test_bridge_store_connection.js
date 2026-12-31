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
	page.quiet_key_fields({ fields_dict: { consumer_key: control("consumer_key"), consumer_secret: control("consumer_secret"), webhook_secret: control("webhook_secret") } });
	assert.deepEqual(calls, ["consumer_key", "consumer_secret", "webhook_secret"]);
	assert.deepEqual(hidden, ["consumer_key:hidden", "consumer_secret:hidden", "webhook_secret:hidden"]);
	assert.deepEqual(page.KEY_FIELDS, ["consumer_key", "consumer_secret", "medusa_secret_key", "webhook_secret", "paystack_secret_key"]);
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
	const doc = { shop_numbers: [{ name: "row-1", item: "NAIL" }, { name: "row-2", item: "CLOTH" }] };
	page.set_queries({
		set_query(fieldname, table, get) {
			const key = typeof table === "string" ? `${table}.${fieldname}` : fieldname;
			queries[key] = (typeof table === "function" ? table : get)(doc, "Bridge Shop Number", "row-2").filters;
		},
	});
	for (const name of ["store_price_list", "sale_price_list", "order_price_list", "b2bking_groups.price_list"]) {
		assert.deepEqual(queries[name], { selling: 1, enabled: 1 }, name);
	}
	assert.deepEqual(queries["b2bking_groups.customer_group"], { is_group: 0 });
	// The units offered are those of the row's own Item.
	assert.deepEqual(queries["shop_numbers.unit"], { item_code: "CLOTH" });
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
	// Add row draws the row and opens its editor before this handler runs (on-screen check of
	// 0.13.3), so the row is emptied through frappe.model.set_value, which redraws both boxes, and
	// not by writing the row alone. The screen is the proof that the boxes show empty; this holds
	// that the handler asks Frappe to empty them.
	const row = { doctype: "Bridge B2BKing Group", name: "new-row-1", customer_group: "Individual", price_list: "Wholesale" };
	const calls = [];
	global.frappe.get_doc = (doctype, name) => (doctype === row.doctype && name === row.name ? row : undefined);
	global.frappe.model = {
		set_value(doctype, name, values) {
			calls.push([doctype, name, values]);
			Object.assign(row, values);
			return Promise.resolve();
		},
	};
	try {
		const done = handlers["Bridge B2BKing Group"].b2bking_groups_add({}, row.doctype, row.name);
		assert.ok(done && typeof done.then === "function", "the handler hands Frappe the set_value's promise");
	} finally {
		delete global.frappe.get_doc;
		delete global.frappe.model;
	}
	assert.deepEqual(calls, [["Bridge B2BKing Group", "new-row-1", { customer_group: null, price_list: null }]]);
	assert.equal(row.customer_group, null);
	assert.equal(row.price_list, null);
	assert.deepEqual(page.GROUP_BOXES_LEFT_EMPTY, ["customer_group", "price_list"]);
});

test("a new row Frappe left empty is not touched, and only the box Frappe filled is emptied", () => {
	const rows = {
		bare: { doctype: "Bridge B2BKing Group", name: "bare", customer_group: null },
		one: { doctype: "Bridge B2BKing Group", name: "one", customer_group: "Individual", price_list: null },
	};
	const calls = [];
	global.frappe.get_doc = (doctype, name) => rows[name];
	global.frappe.model = { set_value: (doctype, name, values) => calls.push([name, values]) };
	try {
		handlers["Bridge B2BKing Group"].b2bking_groups_add({}, "Bridge B2BKing Group", "bare");
		handlers["Bridge B2BKing Group"].b2bking_groups_add({}, "Bridge B2BKing Group", "one");
		handlers["Bridge B2BKing Group"].b2bking_groups_add({}, "Bridge B2BKing Group", "gone");
	} finally {
		delete global.frappe.get_doc;
		delete global.frappe.model;
	}
	assert.deepEqual(calls, [["one", { customer_group: null }]]);
});

test("the Take in as imported question says only published products are taken in (wording point 1 of 0.13.3)", () => {
	// The check of 0.13.3 on screen: it said "Every product of this store's holding list becomes a
	// draft product", where 7 of 13 were taken in and the rest held back.
	const text = page.TAKE_IN_QUESTION;
	assert.doesNotMatch(text, /Every product of this store's holding list becomes/);
	assert.match(text, /^Every product of this store's holding list that is published at the store becomes a draft product in the PIM/);
	assert.match(text, /A product not published there, such as one pending review or a draft, is held back/);
	// The kind is named as the server names it.
	const server = fs.readFileSync(path.resolve(__dirname, "..", "..", "woocommerce", "take_in_imported.py"), "utf8");
	const kind = server.match(/^NOT_PUBLISHED = "([^"]+)"$/m)[1];
	assert.equal(kind, "Not Published at the Store");
	assert.ok(text.includes(`listed in Intake Exceptions as ${kind}; the line there says what to do.`), text);
	assert.match(text, /Nothing is changed at the store\.$/);
});

test("Bring in orders with no day says the server's refusal at once and asks nothing (wording point 4 of 0.13.3)", () => {
	// The server's words, joined from orders.no_day_words, are the page's word for word.
	const server = fs.readFileSync(path.resolve(__dirname, "..", "..", "woocommerce", "orders.py"), "utf8");
	const body = server.slice(server.indexOf("def no_day_words():"), server.indexOf("def keep_order("));
	const words = [...body.matchAll(/^\s*"([^"]*)"\s*$/gm)].map((m) => m[1]).join("");
	assert.ok(words.length > 200, words);
	assert.equal(page.NO_ORDER_DAY, words);
	assert.match(page.NO_ORDER_DAY, /^No orders were read: no day is chosen in Only Orders Placed From/);
	// Known to be empty only when nothing on the page is unsaved.
	const form = (drafts_from, dirty) => ({ doc: { drafts_from }, is_dirty: () => dirty });
	assert.equal(page.order_day_missing(form(null, false)), true);
	assert.equal(page.order_day_missing(form("", false)), true);
	assert.equal(page.order_day_missing(form("2026-01-01", false)), false);
	assert.equal(page.order_day_missing(form(null, true)), false, "unsaved: the saved day is not known, so the server decides");
	assert.equal(page.order_day_missing(form("2026-01-01", true)), false);
});
