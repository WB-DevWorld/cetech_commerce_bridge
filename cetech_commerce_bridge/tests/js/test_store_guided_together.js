const test = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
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

// ---- Each person's own work first (guided/buying.py and `lead`) --------------------------------

const RECEIVE = {
	key: "receive",
	title: "Goods to receive",
	count: 7,
	more: 5,
	rows: [
		{ title: "Receive the goods from Another Supplier", line: "Purchase Order PO-1 · 2 × Hammer · for 1 customer", mark: "A customer waits for this", action: { kind: "make", method: "x.make_purchase_receipt", doctype: "Purchase Order", name: "PO-1", label: "Receive the goods" } },
		{ title: "Receive the goods from Made-up Supplier", line: "Purchase Order PO-2 · 12 Pack × Toothbrush", needed: "Expected by 28 Dec 2026", action: { kind: "make", method: "x.make_purchase_receipt", doctype: "Purchase Order", name: "PO-2", label: "Receive the goods" } },
	],
	lists: [{ label: "All Purchase Orders with goods still to come", doctype: "Purchase Order", filters: { docstatus: 1, status: ["in", ["To Receive and Bill", "To Receive"]] }, count: 7 }],
};
const FINISH = { key: "finish", title: "Purchase Orders to finish", count: 1, more: 0, lists: [], rows: [{ title: "Check it, then place the order", line: "Purchase Order PO-3", late: "It is above what you may place: someone with the Purchase Manager role approves it.", action: { kind: "open", doctype: "Purchase Order", name: "PO-3", label: "Check the Purchase Order" } }] };
const PACK = { key: "pack", title: "Orders to pack", count: 1, mine: true, kind: "tasks", rows: [{ title: "Order 8: pack it", line: "Shop", doctype: "Sales Order", name: "SO-8" }] };
const REQUESTS = { takes: true, mine: 1, groups: [TELL], waiting: { key: "waiting", title: "x", count: 0 } };
const START = "A customer asks for something we do not have";

function order(html, names) {
	const places = names.map((name) => html.indexOf(name));
	places.forEach((place, index) => assert.ok(place >= 0, names[index] + " is not on the page"));
	assert.deepEqual(places.slice().sort((a, b) => a - b), places, names.join(" < "));
}

test("a group of buying shows its first rows, how many more, and the way to ERPNext's own list", () => {
	const html = requests.buyingHtml(RECEIVE);
	assert.match(html, /<h2>Goods to receive <span class="cb-count">7<\/span><\/h2>/);
	assert.match(html, /data-rq="make" data-doctype="Purchase Order" data-name="PO-2" data-method="x.make_purchase_receipt"/);
	// What a customer waits for is said in words on its row, and only there.
	assert.equal(html.split("A customer waits for this").length - 1, 1);
	assert.match(html, /and 5 more/);
	assert.match(html, /data-rq="list" data-doctype="Purchase Order" data-filters="\{&quot;docstatus&quot;:1,&quot;status&quot;:\[&quot;in&quot;,\[&quot;To Receive and Bill&quot;,&quot;To Receive&quot;\]\]\}"/);
	assert.match(html, /All Purchase Orders with goods still to come \(7\)/);
	// A group that is shown in full offers no list.
	const whole = requests.buyingHtml(FINISH);
	assert.ok(!whole.includes('data-rq="list"'));
	assert.match(whole, /<span class="cb-why">It is above what you may place/);
});

test("a storekeeper's page starts with goods to receive and orders to pack", () => {
	const html = page.homeHtml(home({ lead: "stock", groups: [BOOK, PACK], buying: [RECEIVE, FINISH], requests: REQUESTS }));
	order(html, ["Goods to receive", "Orders to pack", "Customers to tell", "Purchase Orders to finish", "Payments to book", START]);
});

test("goods to check and put on the shelf follow goods to receive for a storekeeper", () => {
	const shelf = {
		key: "shelf",
		title: "Goods to check and put on the shelf",
		count: 1,
		more: 0,
		lists: [],
		rows: [{ title: "Check the goods, then put them on the shelf", line: "72 pieces in Goods Received, To Check", action: { kind: "make", method: "x.to_the_shelf", doctype: "Purchase Receipt", name: "PR-1", label: "Put them on the shelf" } }],
	};
	const html = page.homeHtml(home({ lead: "stock", groups: [BOOK, PACK], buying: [RECEIVE, shelf, FINISH], requests: REQUESTS }));
	order(html, ["Goods to receive", "Goods to check and put on the shelf", "Orders to pack", "Customers to tell", "Purchase Orders to finish"]);
	assert.match(html, /data-rq="make" data-doctype="Purchase Receipt" data-name="PR-1" data-method="x.to_the_shelf"/);
});

test("a buyer's page starts with buying, accounts' with payments to book, sales staff's with orders and customers to tell", () => {
	const all = { groups: [BOOK, PACK], buying: [RECEIVE, FINISH], requests: REQUESTS };
	order(page.homeHtml(home(Object.assign({ lead: "buying" }, all))), ["Purchase Orders to finish", "Goods to receive", "Customers to tell", START]);
	order(page.homeHtml(home(Object.assign({ lead: "accounts" }, all))), ["Payments to book", "Customers to tell", "Goods to receive", START]);
	order(page.homeHtml(home(Object.assign({ lead: "sales" }, all))), [START, "Customers to tell", "Orders to pack", "Goods to receive", "Payments to book"]);
});

test("a supplier's bills follow the payments of orders for accounts, and stand last for anybody else", () => {
	const row = (title) => [{ title: title, line: "PR-1", action: { kind: "make", method: "x.bill_for", doctype: "Purchase Receipt", name: "PR-1", label: "Write down the bill" } }];
	const bills = { key: "bills", title: "Suppliers' bills to write down", count: 1, more: 0, lists: [], rows: row("Write down the bill of Kojo") };
	const pay = { key: "pay", title: "Suppliers' bills to pay", count: 1, more: 0, lists: [], rows: row("Pay 10 to Kojo") };
	const all = { groups: [BOOK, PACK], buying: [RECEIVE, FINISH, bills, pay], requests: REQUESTS };
	const [write, due] = ["Suppliers&#39; bills to write down", "Suppliers&#39; bills to pay"];
	order(page.homeHtml(home(Object.assign({ lead: "accounts" }, all))), ["Payments to book", write, due, "Customers to tell", "Goods to receive"]);
	order(page.homeHtml(home(Object.assign({ lead: "buying" }, all))), ["Purchase Orders to finish", "Goods to receive", write, due]);
	const html = page.homeHtml(home(Object.assign({ lead: "accounts" }, all)));
	assert.equal(html.split("<h2>" + write).length - 1, 1);
});

test("whoever orders can write down what they bought at the market, and nobody else is offered it", () => {
	const method = "cetech_commerce_bridge.guided.market.new_purchase";
	const words = "I bought goods at the market with cash";
	const html = page.homeHtml(home({ lead: "buying", buying: [FINISH], requests: REQUESTS, market: method }));
	order(html, ["Purchase Orders to finish", START, words]);
	assert.ok(html.includes('data-rq="fresh" data-method="' + method + '"'));
	assert.ok(!page.homeHtml(home({ lead: "buying", buying: [FINISH], requests: REQUESTS, market: null })).includes(words));
	assert.ok(fs.readFileSync(path.join(ROOT, "guided", "market.py"), "utf8").includes('"' + method + '"'));
	// The press opens what the server filled in, unsaved.
	const calls = [];
	requests.openFresh({ call: (options) => { calls.push(options.method); options.callback({ message: { doctype: "Purchase Order", name: "new-1" } }); }, model: { sync: (doc) => calls.push(doc.name) }, set_route: (...parts) => calls.push(parts) }, { method: method });
	assert.deepEqual(calls, [method, "new-1", ["Form", "Purchase Order", "new-1"]]);
});

test("the way to a new request is not on the page of somebody who may not write one down", () => {
	const html = page.homeHtml(home({ lead: "stock", buying: [RECEIVE], requests: Object.assign({}, REQUESTS, { takes: false }) }));
	assert.ok(!html.includes("cb-start"));
	// Buying work alone is something that waits.
	assert.ok(!page.homeHtml(home({ lead: "stock", buying: [RECEIVE] })).includes("Nothing is waiting for you"));
});

test("the line over an order's form asks before a submit in its button's words too", () => {
	const asked = [];
	const button = { action: "submit_here", label: "Submit the Sales Order" };
	const frappe = {
		confirm: (words, yes) => (asked.push(words), yes()),
		call: (options) => options.callback({ message: { next: { buttons: [button] }, also: [] } }),
	};
	const frm = {
		doctype: "Sales Order",
		docname: "SAL-ORD-2026-00001",
		doc: { name: "SAL-ORD-2026-00001" },
		submitted: 0,
		savesubmit() {
			frappe.confirm("Permanently Submit SAL-ORD-2026-00001?", () => (this.submitted += 1));
		},
	};
	orders.act(button, {}, { frappe: frappe, frm: frm });
	assert.deepEqual(asked, ["Submit the Sales Order? After this, Sales Order SAL-ORD-2026-00001 cannot be changed, only cancelled."]);
	assert.equal(frm.submitted, 1);
});
