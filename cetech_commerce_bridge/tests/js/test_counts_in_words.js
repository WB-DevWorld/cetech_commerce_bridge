// Rule 12, numbers agree with their words, and no code a person cannot recognise on screen.
// From the staff guide's walk of 30 Nov 2026: "for the 1 store products ticked" (twice), "Put
// these 1 store products back", "1 matched in batch 9mb0diavoa.".
const test = require("node:test");
const assert = require("node:assert/strict");
const path = require("node:path");

const APP_DIR = path.resolve(__dirname, "..", "..");
const DOCTYPES = path.join(APP_DIR, "commerce_bridge", "doctype");

global.__ = (text) => text;
global.frappe = { ui: { form: { on() {} } }, listview_settings: {} };

const productList = require(path.join(DOCTYPES, "bridge_store_product", "bridge_store_product_list.js"));
const batch = require(path.join(DOCTYPES, "bridge_intake_batch", "bridge_intake_batch.js"));
const connection = require(path.join(DOCTYPES, "bridge_store_connection", "bridge_store_connection.js"));
const prices = require(path.join(APP_DIR, "public", "js", "store_connection_prices.js"));

test("the store products list is set up for Frappe as before", () => {
	const settings = global.frappe.listview_settings["Bridge Store Product"];
	assert.equal(typeof settings.onload, "function");
	assert.deepEqual(settings.get_indicator({ intake_state: "Matched by a Person" })[0], "Matched by a Person");
	assert.deepEqual(settings.get_indicator({ suggestion: "Same Product" }), ["Same Product", "green", "suggestion,=,Same Product"]);
});

test("one store product ticked is asked about as one", () => {
	assert.equal(
		productList.asking("confirm", 1),
		"Confirm the suggested PIM product for the store product ticked? It is one intake batch, and it can be undone."
	);
	assert.equal(
		productList.asking("take_in", 1),
		"Make a new PIM product, with its items and their ERPNext Items, for the store product ticked? It is one intake batch, and it can be undone."
	);
	assert.match(productList.asking("later", 3), /^Leave for later for the 3 store products ticked\?/);
});

test("what was done is said in words, and the batch is a link in words, not its code", () => {
	assert.equal(productList.done("confirm", 1), "1 store product matched.");
	assert.equal(productList.done("confirm", 4), "4 store products matched.");
	assert.equal(productList.done("take_in", 1), "1 store product taken in as new.");
	assert.equal(productList.done("later", 2), "2 store products left for later.");
	const alerts = [];
	const actions = {};
	global.frappe = {
		...global.frappe,
		msgprint() {},
		confirm(text, yes) {
			yes();
		},
		call(options) {
			options.callback({ message: "9mb0diavoa" });
		},
		show_alert(message) {
			alerts.push(message.message);
		},
	};
	productList.mount({
		get_checked_items: () => ["store-product-1"],
		refresh() {},
		page: { add_actions_menu_item: (label, action) => (actions[label] = action) },
	});
	actions["Confirm suggested matches"]();
	const shown = alerts[0].replace(/<[^>]*>/g, "");
	assert.equal(shown, "1 store product matched. " + productList.BATCH_LINK);
	assert.doesNotMatch(shown, /9mb0diavoa/);
	assert.match(alerts[0], /href="\/desk\/bridge-intake-batch\/9mb0diavoa"/);
});

test("undoing a batch of one store product asks about one", () => {
	assert.equal(batch.undoQuestion(1), "Put this store product back as it was before this batch?");
	assert.equal(batch.undoQuestion(5), "Put these 5 store products back as they were before this batch?");
});

test("undoing a batch of Take in as imported says that changes made by hand are lost", () => {
	assert.equal(
		batch.undoQuestion(1, "Take In As Imported"),
		"Remove the draft product this batch took in, and put its store product back as waiting? Changes made by hand to it since are lost."
	);
	assert.equal(
		batch.undoQuestion(50, "Take In As Imported"),
		"Remove the 50 draft products this batch took in, and put their store products back as waiting? Changes made by hand to these draft products since are lost."
	);
	assert.equal(batch.undoQuestion(2, "Confirm Matches"), "Put these 2 store products back as they were before this batch?");
});

test("the connection's answers count in words", () => {
	assert.equal(connection.mapWords({ new: 1, suggested: 0 }), "Map updated: 1 new line, 0 suggested.");
	assert.equal(connection.mapWords({ new: 3, suggested: 1 }), "Map updated: 3 new lines, 1 suggested.");
	assert.equal(connection.listedWords("stock", 1), "1 stock figure put on the send list.");
	assert.equal(connection.listedWords("stock", 12), "12 stock figures put on the send list.");
	assert.equal(connection.listedWords("prices", 1), "1 price put on the send list.");
	assert.equal(connection.listedWords("prices", 0), "0 prices put on the send list.");
});

test("Send prices now says how many waiting prices it took back (W.18)", () => {
	assert.equal(
		connection.listedWords("prices", 0, 2),
		"0 prices put on the send list. 2 waiting prices taken back (each says why on the send list)."
	);
	assert.equal(
		connection.listedWords("prices", 3, 1),
		"3 prices put on the send list. 1 waiting price taken back (it says why on the send list)."
	);
	assert.equal(connection.listedWords("prices", 3, 0), "3 prices put on the send list.");
});

test("one group price put on the send list is one", () => {
	const buttons = {};
	const alerts = [];
	global.frappe = {
		ui: { form: { on() {} } },
		session: { user: "manager@example.com" },
		user_roles: ["PIM Manager"],
		call(options) {
			options.callback({ message: { listed: 1 } });
		},
		show_alert(message) {
			alerts.push(message.message);
		},
	};
	prices.mount({
		doc: { name: "shop", external_instance: "shop", send_group_prices: 1 },
		reload_doc() {},
		add_custom_button: (label, action) => (buttons[label] = action),
	});
	buttons["Send group prices now"]();
	assert.deepEqual(alerts, ["1 group price put on the send list."]);
});
