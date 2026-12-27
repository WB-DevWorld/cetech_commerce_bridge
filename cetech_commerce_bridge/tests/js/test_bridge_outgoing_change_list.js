const test = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");

global.frappe = { listview_settings: {} };

const APP_DIR = path.resolve(__dirname, "..", "..");
const list = require(path.join(APP_DIR, "commerce_bridge", "doctype", "bridge_outgoing_change", "bridge_outgoing_change_list.js"));

test("Try again now is on the send list for a PIM Manager or System Manager only", () => {
	const added = [];
	const listview = { page: { add_actions_menu_item: (label) => added.push(label) } };
	const settings = global.frappe.listview_settings["Bridge Outgoing Change"];
	global.frappe.session = { user: "clerk@example.com" };
	global.frappe.user_roles = ["Sales Manager"];
	settings.onload(listview);
	assert.deepEqual(added, []);
	global.frappe.user_roles = ["PIM Manager"];
	settings.onload(listview);
	assert.deepEqual(added, ["Try again now"]);
	assert.ok(list.offered("Administrator", []));
});

test("the message says how many go again, how many were left, and what to do with one not confirmed", () => {
	const words = list.summary({ again: 12, skipped: 3 });
	assert.match(words, /^To be sent again: 12\. Left as they were: 3\./);
	assert.match(words, /Not Confirmed may already be at the store/);
});

test("more than the most at once is refused before the question, with the same limit as the store app", () => {
	assert.equal(list.tooMany(list.MOST_AT_ONCE), null);
	assert.match(list.tooMany(501), /^501 changes are ticked\. At most 500/);
	const outbox = fs.readFileSync(path.join(APP_DIR, "sending", "outbox.py"), "utf8");
	assert.match(outbox, new RegExp("^MOST_AT_ONCE = " + list.MOST_AT_ONCE + "$", "m"));
});

test("a change closed without a word to the store does not stand as Sent in the list", () => {
	const settings = global.frappe.listview_settings["Bridge Outgoing Change"];
	assert.ok(settings.add_fields.includes("nothing_told"));
	assert.deepEqual(settings.get_indicator({ status: "Sent" }).slice(0, 2), ["Sent", "green"]);
	assert.deepEqual(settings.get_indicator({ status: "Sent", nothing_told: "Nothing to tell." }).slice(0, 2), [
		"Nothing to Send",
		"gray",
	]);
});
