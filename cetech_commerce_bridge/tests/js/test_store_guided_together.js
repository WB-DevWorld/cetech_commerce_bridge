const test = require("node:test");
const assert = require("node:assert/strict");
const path = require("node:path");

// The first page with both guided files loaded, as the desk loads them: the way before the product
// (`storeGuidedRequests`) and the way after it (`storeGuided`). Each has its own name on the page, so
// neither answers for the other.
const ROOT = path.resolve(__dirname, "..", "..");
const requests = require(path.join(ROOT, "public", "js", "store_guided_requests.js"));
const orders = require(path.join(ROOT, "public", "js", "store_guided_orders.js"));
const page = require(path.join(ROOT, "commerce_bridge", "page", "store_home", "store_home.js"));

const home = (more) => Object.assign({ first_name: "Ama", groups: [], shops: [], sees_orders: true, sees_products: false }, more);
const TELL = { key: "tell", title: "Customers to tell", count: 1, rows: [{ title: "Tell Ama", line: "2 × Hammer", go: "request/ASK-1" }] };
const BOOK = {
	key: "book",
	title: "Payments to book",
	note: "Each is a draft.",
	count: 1,
	mine: true,
	kind: "tasks",
	rows: [{ title: "Order 7: check and book the payment", line: "Shop · paid on 1 Dec", end: "GHS 5.00", doctype: "Payment Entry", name: "ACC-PAY-7" }],
};

test("both files are on the page under their own names", () => {
	assert.equal(globalThis.storeGuidedRequests, requests);
	assert.equal(globalThis.storeGuided, orders);
	assert.notEqual(requests, orders);
});

test("the first page shows a person's requests and their part of the orders together", () => {
	const html = page.homeHtml(home({ groups: [BOOK], requests: { takes: true, mine: 1, groups: [TELL], waiting: { key: "waiting", title: "Requests that wait for someone else", count: 0 } } }));
	assert.match(html, /Here is what needs you, first things first\./);
	assert.match(html, /Customers to tell/);
	assert.match(html, /data-go="request\/ASK-1"/);
	assert.match(html, /Payments to book/);
	assert.match(html, /data-act="sg-open" data-doctype="Payment Entry" data-name="ACC-PAY-7"/);
	// Requests first, then the order tasks: a person reads the page top to bottom.
	assert.ok(html.indexOf("Customers to tell") < html.indexOf("Payments to book"));
});

test("somebody with only requests waiting is not told that nothing waits, and neither is somebody with only order tasks", () => {
	const onlyRequests = page.homeHtml(home({ requests: { takes: false, mine: 1, groups: [TELL], waiting: { key: "waiting", title: "x", count: 0 } } }));
	assert.ok(!onlyRequests.includes("Nothing is waiting for you"));
	const onlyTasks = page.homeHtml(home({ groups: [BOOK], requests: { takes: false, mine: 0, groups: [], waiting: { key: "waiting", title: "x", count: 0 } } }));
	assert.ok(!onlyTasks.includes("Nothing is waiting for you"));
	const nothing = page.homeHtml(home({ requests: { takes: false, mine: 0, groups: [], waiting: { key: "waiting", title: "x", count: 0 } } }));
	assert.match(nothing, /Nothing is waiting for you/);
});

test("the count of customers to tell is said once: by the requests' own rows", () => {
	const old = { key: "tell", title: "Customers to tell", count: 1, rows: [], mine: true, kind: "list", list: "Bridge Customer Request", filters: {} };
	const html = page.homeHtml(home({ groups: [old, BOOK], requests: { takes: true, mine: 1, groups: [TELL], waiting: { key: "waiting", title: "x", count: 0 } } }));
	assert.equal(html.split("Customers to tell").length - 1, 1);
});
