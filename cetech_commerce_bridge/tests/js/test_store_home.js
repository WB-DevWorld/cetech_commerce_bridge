const test = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");

const PAGE = path.resolve(__dirname, "..", "..", "commerce_bridge", "page", "store_home");
const page = require(path.join(PAGE, "store_home.js"));
const python = fs.readFileSync(path.resolve(__dirname, "..", "..", "simple.py"), "utf8");

const ROW = { name: "s-o-1", number: "1", customer: "<b>Ama</b>", shop: "Shop", placed: "1 Dec", total: "GHS 5.00", why: "No Item. More about it.", state: { label: "Needs help", tone: "orange" } };
const home = (more) => Object.assign({ first_name: "Ama", groups: [], shops: [], sees_orders: true, sees_products: false }, more);

test("what a customer typed is never read as markup", () => {
	const html = page.ordersHtml({ group: "", search: '"><script>', rows: [ROW] });
	assert.ok(!html.includes("<b>Ama") && !html.includes("<script>"));
	assert.ok(html.includes("&lt;b&gt;Ama"));
});

test("somebody with nothing to do is told so", () => {
	assert.match(page.homeHtml(home()), /Nothing is waiting for you/);
});

test("what somebody else does is one line with its count, not a list of work", () => {
	const html = page.homeHtml(home({ groups: [{ key: "paid", title: "Paid orders to start", count: 3, rows: [ROW], mine: false, kind: "orders" }] }));
	assert.match(html, /Waiting for a Sales Manager/);
	assert.match(html, /Nothing is waiting for you/);
	assert.ok(!html.includes("data-order"));
});

test("orders that wait for their money are one line with its count, and the line opens their list", () => {
	const html = page.homeHtml(home({ groups: [{ key: "money", title: "Orders that wait for their money", note: "Pack nothing yet.", count: 2, rows: [], mine: true, kind: "line" }] }));
	assert.match(html, /data-go="orders\/money"/);
	assert.match(html, /Pack nothing yet\./);
	assert.ok(!html.includes("Waiting for a Sales Manager"));
	assert.equal(html.split("Orders that wait for their money").length, 2);
});

test("a group shows its first orders and the way to all of them", () => {
	const group = { key: "stopped", title: "Orders that need help", count: 9, rows: [ROW], mine: true, kind: "orders" };
	const html = page.homeHtml(home({ groups: [group] }));
	assert.match(html, /data-go="orders\/stopped"/);
	assert.match(html, /No Item\./);
	assert.ok(!html.includes("More about it"));
});

test("the first button of a step is the main one and stands with the reason", () => {
	const html = page.nextHtml({ tone: "orange", title: "Check the payment", why: "Twice used", buttons: [{ label: "The payment is right" }, { label: "Dealt With by Hand" }] });
	assert.equal(html.match(/cb-btn primary/g).length, 1);
	assert.ok(html.indexOf("Twice used") < html.indexOf("The payment is right"));
	assert.match(page.askHtml("What did you check?", "Save"), /<label for="cb-note">What did you check\?/);
});

test("a press that only takes something back is not dark on the page either", () => {
	const html = page.nextHtml({ tone: "green", title: "Nothing more is sent", why: "1 x Rope came back", buttons: [{ label: "Open the Sales Order", minor: 1 }] });
	assert.ok(html.includes("Open the Sales Order"));
	assert.ok(!html.includes("cb-btn primary"));
});

test("the groups of the page are the groups the server makes, under the same names", () => {
	for (const [key, title] of Object.entries(page.GROUPS)) {
		assert.ok(python.includes(`"${key}"`) && python.includes(`_("${title}")`), key);
	}
});

test("a phone number becomes one a phone can call", () => {
	const order = { number: "1", next: { tone: "gray", title: "x", buttons: [] }, lines: [], money: [], papers: [], total: "GHS 1", customer: { phone: "024 000-0000" }, delivery: {} };
	assert.match(page.orderHtml(order), /href="tel:0240000000"/);
});
