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
	assert.deepEqual(page.buttons({ name: "s", send_quantity_prices: 1 }, ["PIM Manager"]), [
		"read_groups",
		"read_rules",
		"send_quantity_prices",
	]);
	assert.deepEqual(page.buttons({ name: "s", send_currency_prices: 1 }, ["PIM Manager"]), [
		"read_groups",
		"read_rules",
		"send_currency_prices",
	]);
	assert.equal(page.currency_prices_sent({ listed: 2 }), "The prices of 2 products put on the send list.");
	assert.match(page.currency_prices_sent({ unchanged: 4 }), /^Nothing to send/);
	assert.equal(page.quantity_prices_sent({ listed: 1, ended: 0 }), "Quantity prices of 1 product put on the send list.");
	assert.equal(page.quantity_prices_sent({ listed: 2, ended: 1 }), "Quantity prices of 3 products put on the send list.");
	assert.match(page.quantity_prices_sent({ unchanged: 4 }), /^Nothing to send/);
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

test("Send group prices now says how many waiting group prices it took back (W.18)", () => {
	assert.equal(page.group_prices_sent({ listed: 0 }), "0 group prices put on the send list.");
	assert.equal(page.group_prices_sent({ listed: 1, taken_back: 0 }), "1 group price put on the send list.");
	assert.equal(
		page.group_prices_sent({ listed: 0, taken_back: 2 }),
		"0 group prices put on the send list. 2 waiting group prices taken back (each says why on the send list)."
	);
	assert.equal(
		page.group_prices_sent({ listed: 4, taken_back: 1 }),
		"4 group prices put on the send list. 1 waiting group price taken back (it says why on the send list)."
	);
});

test("every switch of the new section starts off, and the section is the last on the form", () => {
	for (const name of ["send_group_prices", "send_quantity_prices", "quantity_prices_are_prices", "read_customer_groups"]) {
		assert.equal(meta.fields.find((field) => field.fieldname === name).default, "0", name);
	}
	const order = meta.field_order;
	assert.ok(order.indexOf("wholesale_section") > order.indexOf("orders_section"));
});

// The staff guide's walk of 30 Nov 2026: with nothing read, the person landed on an empty list and
// the reason was only in a note on the connection.
function pressReadRules(answer) {
	const buttons = {};
	const said = { msgprint: [], alerts: [], routes: [] };
	global.__ = (text) => text;
	global.frappe = {
		ui: { form: { on() {} } },
		session: { user: "manager@example.com" },
		user_roles: ["PIM Manager"],
		confirm(text, yes) {
			yes();
		},
		call(options) {
			options.callback({ message: answer });
		},
		msgprint(message) {
			said.msgprint.push(message.message);
		},
		show_alert(message) {
			said.alerts.push(message.message);
		},
		set_route(...route) {
			said.routes.push(route);
		},
	};
	page.mount({
		doc: { name: "shop", external_instance: "shop" },
		reload_doc() {},
		add_custom_button: (label, action) => (buttons[label] = action),
	});
	buttons["Read the store's price rules"]();
	return said;
}

test("with nothing read, the reason is said on the connection and no empty list opens", () => {
	const reason = "B2BKing's rules were not read, because the store could not be reached.";
	const said = pressReadRules({ lines: 0, note: reason });
	assert.deepEqual(said.routes, []);
	assert.deepEqual(said.msgprint, [reason]);
});

test("with lines read, the list opens and the note goes with it", () => {
	const said = pressReadRules({ lines: 3, Agrees: 3, note: "1 published B2BKing rule listed." });
	assert.deepEqual(said.routes, [["List", "Bridge Store Price Line", { external_instance: "shop" }]]);
	assert.deepEqual(said.alerts, ["1 published B2BKing rule listed."]);
	assert.deepEqual(said.msgprint, []);
});
