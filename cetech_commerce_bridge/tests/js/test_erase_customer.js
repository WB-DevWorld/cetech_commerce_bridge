const test = require("node:test");
const assert = require("node:assert/strict");
const path = require("node:path");

const erase = require(path.resolve(__dirname, "..", "..", "public", "js", "erase_customer.js"));

const ANSWER = {
	seen: "abc",
	word: "ERASE",
	blocked: [],
	words: "2 store orders, 1 incoming message",
	several_names: 0,
	orders: [
		{ name: "shop-o-1", number: "1", store: "shop", who: "<b>Ama</b>", placed: "1 Dec 2026" },
		{ name: "shop-o-2", number: "2", store: "shop", who: null, placed: null },
	],
	maybe: [],
	maybe_words: "",
	erpnext: [{ doctype: "Sales Order", label: "Sales Orders", total: 25, names: ["SO-1", "SO-2"] }],
};

test("the page names every order, what stays, and what a person does by hand", () => {
	const html = erase.page(ANSWER);
	assert.match(html, /2 store orders, 1 incoming message/);
	assert.match(html, /\/desk\/bridge-store-order\/shop-o-1/);
	assert.match(html, /\/desk\/sales-order\/SO-1/);
	assert.match(html, /and 23 more/);
	assert.match(html, /What you do by hand/);
	assert.doesNotMatch(html, /May be the same customer/);
	assert.doesNotMatch(html, /different names/);
});

test("a customer's name is shown as text", () => {
	assert.match(erase.page(ANSWER), /&lt;b&gt;Ama&lt;\/b&gt;/);
	assert.doesNotMatch(erase.page(ANSWER), /<b>Ama/);
});

test("what stands in the way, several names and look-alikes are said", () => {
	const html = erase.page({
		...ANSWER,
		blocked: ["Store orders still waiting to be dealt with: 1."],
		several_names: 3,
		maybe: [{ name: "shop-o-9", number: "9", store: "shop", who: "Esi" }],
		maybe_words: "40 other orders have the same phone number",
	});
	assert.match(html, /still waiting to be dealt with: 1/);
	assert.match(html, /carry 3 different names/);
	assert.match(html, /40 other orders have the same phone number/);
});

test("only a System Manager has it in the menu", () => {
	const buttons = [];
	const frm = { is_new: () => false, page: { add_menu_item: (label) => buttons.push(label) } };
	for (const [roles, expected] of [
		[["Sales Manager"], 0],
		[["System Manager"], 1],
	]) {
		buttons.length = 0;
		globalThis.frappe = { user: { has_role: (role) => roles.includes(role) } };
		erase.mount(frm);
		assert.equal(buttons.length, expected);
	}
	delete globalThis.frappe;
});
