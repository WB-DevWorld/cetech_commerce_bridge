// The page Staff Access (commerce_bridge/page/staff_access): what an administrator reads before pressing.
const test = require("node:test");
const assert = require("node:assert/strict");
const path = require("node:path");

global.__ = (text) => text;
const page = require(path.resolve(__dirname, "..", "..", "commerce_bridge", "page", "staff_access", "staff_access.js"));

const person = (values) =>
	Object.assign({ login: "a@example.com", name: "Ama <b>", employee: "HR-1", last_login: null, other_system: false, administrator: false, profiles: [], by_hand: true, roles: 7, companies: [], can: [], risky: [] }, values);
const change = (values) =>
	Object.assign(
		{ refused: null, profiles: [], gains: [], loses: [], roles_gained: [], roles_lost: [], by_hand: false, risky: [], lacks: [], becomes_administrator: false, stops_administrator: false, self: false, every_company: false, same: false },
		values
	);

test("the list says how each person stands, and a name is never markup", () => {
	const html = page.listHtml({ people: [person(), person({ login: "b@example.com", name: "Kofi", profiles: ["Cashier"], companies: ["CETECH Ghana"], administrator: true })], administrators: ["b@example.com"], ready_made_missing: [] });
	assert.match(html, /Ama &lt;b&gt;/);
	assert.match(html, /7 roles given by hand/);
	assert.match(html, /Every company/);
	assert.match(html, /1 person is an administrator/);
	assert.match(html, /never signed in/);
});

test("nothing can be saved when it is refused or changes nothing", () => {
	assert.doesNotMatch(page.changeHtml(change({ refused: "This is the last administrator" }), "Ama"), /data-act="save"/);
	assert.doesNotMatch(page.changeHtml(change({ same: true }), "Ama"), /data-act="save"/);
});

test("what comes, what goes and what is risky stand before the button", () => {
	const html = page.changeHtml(
		change({ gains: ["Order goods"], loses: ["Sell"], by_hand: true, every_company: true, roles_lost: ["Sales User"], risky: [{ one: "Order goods", other: "Book payments", weight: "high", why: "could order and pay without a second person" }], lacks: ["Item", "Supplier", "Bin", "Batch"] }),
		"Ama"
	);
	const button = html.indexOf('data-act="save"');
	["Order goods", "May not do any more", "without a second person", "sees every company", "Bin, Batch".split(",")[0], "and 1 more", "given by hand"].forEach((words) => {
		assert.ok(html.indexOf(words) !== -1 && html.indexOf(words) < button, words);
	});
});

test("giving up one's own administrator role is said plainly", () => {
	assert.match(page.changeHtml(change({ stops_administrator: true, self: true }), "Ama"), /You stop being an administrator/);
});

test("the ticked boxes are the person's own", () => {
	const html = page.personHtml(
		{ person: person({ profiles: ["Cashier"] }), companies: ["CETECH Ghana", "Other"], profiles: [{ name: "Cashier", about: "Sells", lacks: [] }, { name: "Buyer", about: null, lacks: ["Item"] }] },
		{ companies: ["Other"], profiles: ["Cashier"] }
	);
	assert.match(html, /value="Cashier" checked/);
	assert.match(html, /value="Other" checked/);
	assert.doesNotMatch(html, /value="Buyer" checked/);
	assert.match(html, /Partly empty on this site: Item/);
});

test("the line at the foot is there only while something would change", () => {
	assert.equal(page.footHtml(change({ same: true })), "");
	assert.match(page.footHtml(change({ gains: ["Sell"] })), /1 more kind of work · 0 fewer · 0 high risks/);
	assert.match(page.footHtml(change({ refused: "No" })), /cannot be saved/);
});
