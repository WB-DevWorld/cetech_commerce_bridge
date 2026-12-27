const test = require("node:test");
const assert = require("node:assert/strict");
const path = require("node:path");

const ROOT = path.resolve(__dirname, "..", "..");
const FILE = path.join(ROOT, "public", "js", "store_guided_orders.js");
const guided = require(FILE);
const page = require(path.join(ROOT, "commerce_bridge", "page", "store_home", "store_home.js"));

const STEPS = [
	{ key: "order", label: "Order from the shop", number: 1, state: "done", note: "Done: read on 1 Dec", shown: false, record: { doctype: "Bridge Store Order", name: "s-o-7" } },
	{ key: "sales_order", label: "Sales Order checked", number: 2, state: "here", note: "You are here: a draft", shown: true, record: { doctype: "Sales Order", name: "SO-7" } },
	{ key: "ready", label: "Packed and set aside", number: 3, state: "todo", note: "To do", shown: false, record: null },
];
const order = (more) =>
	Object.assign(
		{
			name: "s-o-7",
			number: "7",
			shop: "Shop <One>",
			company: "Example Trading",
			kind: "collect",
			kind_words: "The customer collects it",
			customer: "<b>Ama</b>",
			total: "GHS 5.00",
			steps: STEPS,
			did: ["Ordered at Shop on 1 Dec.", "Draft Sales Order SO-7 made on 1 Dec."],
			next: {
				tone: "blue",
				title: "Check the Sales Order",
				why: "It is made as a draft.",
				tip: null,
				who: null,
				buttons: [
					{ action: "submit_here", label: "Submit the Sales Order", doctype: "Sales Order", name: "SO-7", does: "Submitting holds the goods." },
					{ action: "deal_with", label: "Dealt With by Hand", ask: "What did you do?" },
				],
			},
			also: [{ title: "Book the payment", why: "A draft waits.", buttons: [{ action: "open", label: "Check and book the payment", doctype: "Payment Entry", name: "PE-7" }] }],
			others: ["Accounts book the payment."],
			back: { label: "Back to order 7", doctype: "Bridge Store Order", name: "s-o-7" },
			queue: { key: "submit", label: "Sales Orders to check", route: "orders/submit" },
		},
		more
	);

// What a press asks of Frappe, written down instead of done.
function desk() {
	const done = [];
	const frappe = {
		set_route: (...parts) => done.push(["route", ...parts]),
		show_alert: (alert) => done.push(["alert", alert.message]),
		confirm: (words, yes) => (done.push(["confirm", words]), yes()),
		prompt: (fields, yes) => (done.push(["prompt", fields[0].label]), yes({ note: "Rang the customer" })),
		call: (options) => (done.push(["call", options.method, options.args]), options.callback({ message: {} })),
		model: {
			open_mapped_doc: (options) =>
				done.push(options.source_name ? ["mapped", options.method, options.source_name] : ["mapped", options.method]),
		},
	};
	const frm = { savesubmit: () => done.push(["submit"]), save: () => done.push(["save"]), cscript: {} };
	return { done, frappe, frm };
}

const at = (data) => ({ dataset: data });

test("the line says which order, each step in words, one main action and what it does", () => {
	const html = guided.bannerHtml(order());
	assert.match(html, /<strong>Order 7<\/strong>/);
	assert.match(html, /Example Trading · The customer collects it/);
	for (const words of ["Done: read on 1 Dec", "You are here: a draft", "To do"]) assert.ok(html.includes(words), words);
	assert.equal(html.match(/sg-btn primary/g).length, 1);
	assert.ok(html.indexOf("sg-btn primary") < html.indexOf("Dealt With by Hand"));
	assert.ok(html.indexOf("Submit the Sales Order") < html.indexOf("Submitting holds the goods."));
	assert.match(html, /Last: Draft Sales Order SO-7 made on 1 Dec\./);
	assert.match(html, /Everything so far \(2\)/);
	assert.match(html, /Also open for you: Book the payment/);
	assert.match(html, /Accounts book the payment\./);
	assert.match(html, /‹ Back to order 7/);
	assert.match(html, /Return to Sales Orders to check/);
});

test("what a customer or a shop typed is never read as markup", () => {
	const html = guided.bannerHtml(order());
	assert.ok(!html.includes("<b>Ama") && !html.includes("Shop <One>"));
	assert.ok(html.includes("&lt;b&gt;Ama") && html.includes("Shop &lt;One&gt;"));
});

test("without the PIM's picture the steps are a plain list and the whole way is left out", () => {
	const html = guided.topHtml(order());
	assert.match(html, /<ol class="sg-steps"/);
	assert.ok(!html.includes("pim-way"));
	assert.match(html, /<li aria-current="step"><strong>Sales Order checked<\/strong> You are here: a draft<\/li>/);
});

test("with the PIM's picture it draws the whole way at Fulfilment and the steps as buttons", () => {
	const asked = [];
	globalThis.pimJourney = {
		strip: (current) => (asked.push(current), '<ol class="pim-way"></ol>'),
		steps: (rows, options) => (asked.push([rows.length, options.act, options.label]), '<nav class="pim-path"></nav>'),
	};
	try {
		const html = guided.topHtml(order());
		assert.deepEqual(asked, ["fulfilment", [3, "sg-step", "The steps of order 7"]]);
		assert.ok(html.indexOf("pim-way") < html.indexOf("Order 7") && html.indexOf("Order 7") < html.indexOf("pim-path"));
		assert.ok(!html.includes("sg-steps"));
	} finally {
		delete globalThis.pimJourney;
	}
});

test("somebody who may not read the store order is shown no customer, no total and no way into it", () => {
	const html = guided.bannerHtml(order({ name: null, customer: null, total: null, back: null, queue: null, also: [] }));
	assert.ok(!html.includes("Ama") && !html.includes("GHS"));
	assert.ok(!html.includes("Back to") && !html.includes("Return to"));
});

test("an order with nothing for this person to press says who acts and offers no button", () => {
	const html = guided.cardHtml({ tone: "blue", title: "Check the Sales Order", why: null, who: "Someone with the Sales User role does this.", buttons: [] });
	assert.match(html, /Someone with the Sales User role does this\./);
	assert.ok(!html.includes("<button"));
});

test("on a form the main action is the form's own Submit, and Save for a note not saved yet", () => {
	const { done, frappe, frm } = desk();
	guided.clicked(at({ act: "sg", sg: "next:0" }), order(), { frappe, frm });
	guided.act({ action: "save_here", label: "Save the draft Delivery Note" }, order(), { frappe, frm });
	assert.deepEqual(done, [["submit"], ["save"]]);
});

test("a press of the order's page made from a form asks first, calls the page's own function and draws again", () => {
	const { done, frappe, frm } = desk();
	let drawn = 0;
	guided.clicked(at({ act: "sg", sg: "next:1" }), order(), { frappe, frm, reload: () => drawn++ });
	assert.deepEqual(done[0], ["prompt", "What did you do?"]);
	assert.deepEqual(done[1], ["call", "cetech_commerce_bridge.woocommerce.orders.deal_with", { name: "s-o-7", note: "Rang the customer" }]);
	assert.equal(drawn, 1);
	const ready = { action: "ready_to_collect", label: "Ready to Collect", confirm: "Is this order packed <and> set aside?" };
	guided.act(ready, order(), { frappe, frm, reload: () => drawn++ });
	assert.deepEqual(done[3], ["confirm", "Is this order packed &lt;and&gt; set aside?"]);
	assert.equal(done[4][1], "cetech_commerce_bridge.collection.ready_to_collect");
	assert.equal(drawn, 2);
	// Somebody who may not read the store order has no such press: nothing is called.
	const before = done.length;
	guided.act({ action: "ready_to_collect", label: "Ready to Collect" }, order({ name: null }), { frappe, frm });
	assert.equal(done.length, before);
});

test("whoever packs an order presses Ready to Collect by its Sales Order, and nothing else of the store order", () => {
	const { done, frappe, frm } = desk();
	let drawn = 0;
	// A storekeeper may not read the store order: the page has no name for it, and the Sales Order they read.
	const theirs = order({ name: null, customer: null, total: null, sales_order: "SO-7" });
	const calls = () => done.filter((entry) => entry[0] === "call");
	guided.act({ action: "ready_to_collect", label: "Ready to Collect" }, theirs, { frappe, frm, reload: () => drawn++ });
	assert.deepEqual(calls()[0], ["call", "cetech_commerce_bridge.collection.ready_to_collect", { sales_order: "SO-7" }]);
	guided.act({ action: "not_ready_after_all", label: "Not Ready After All" }, theirs, { frappe, frm, reload: () => drawn++ });
	assert.deepEqual(calls()[1], ["call", "cetech_commerce_bridge.collection.not_ready_after_all", { sales_order: "SO-7" }]);
	assert.equal(drawn, 2);
	// The other presses of the store order stay closed to them: nothing is asked and nothing is called.
	const before = done.length;
	guided.act({ action: "deal_with", label: "Dealt With by Hand", ask: "What did you do?" }, theirs, { frappe, frm });
	guided.act({ action: "delivery_note", label: "Make its draft Delivery Note" }, theirs, { frappe, frm });
	assert.equal(done.length, before);
	// Somebody who reads the store order presses by its name, as before.
	guided.act({ action: "ready_to_collect", label: "Ready to Collect" }, order({ sales_order: "SO-7" }), { frappe, frm });
	assert.deepEqual(calls()[2][2], { name: "s-o-7" });
});

test("nothing more is sent: asked what was agreed, then said for the Sales Order", () => {
	const { done, frappe, frm } = desk();
	let drawn = 0;
	const button = { action: "nothing_more", label: "Nothing more is sent", ask: "What did you agree with the customer?" };
	guided.act(button, order({ sales_order: "SO-7" }), { frappe, frm, reload: () => drawn++ });
	assert.deepEqual(done[0], ["prompt", "What did you agree with the customer?"]);
	assert.deepEqual(done[1], ["call", "cetech_commerce_bridge.guided.came_back.nothing_more", { sales_order: "SO-7", note: "Rang the customer" }]);
	assert.equal(drawn, 1);
});

test("a press that takes something back is never drawn as the one thing to do", () => {
	const back = { action: "not_ready_after_all", label: "Not Ready After All", minor: 1 };
	const alone = guided.cardHtml({ tone: "blue", title: "Waiting to be collected", why: null, who: "Someone with the Sales User role makes and submits the Delivery Note.", buttons: [back] });
	assert.ok(alone.includes("Not Ready After All"));
	assert.ok(!alone.includes("sg-btn primary"));
	assert.match(alone, /Someone with the Sales User role makes and submits the Delivery Note\./);
	const beside = guided.cardHtml({ tone: "blue", title: "Waiting to be collected", why: null, who: null, buttons: [{ action: "make_note", label: "Make its Delivery Note" }, back] });
	assert.equal(beside.split("sg-btn primary").length, 2);
	assert.ok(beside.indexOf("sg-btn primary") < beside.indexOf("Make its Delivery Note"));
});

test("making the Delivery Note from the Sales Order's form is ERPNext's own Create, Delivery Note", () => {
	const { done, frappe, frm } = desk();
	const button = { action: "make_note", label: "Make its Delivery Note", doctype: "Sales Order", name: "SO-7" };
	const MAKE = "erpnext.selling.doctype.sales_order.sales_order.make_delivery_note";
	Object.assign(frm, { doctype: "Sales Order", doc: { name: "SO-7" } });
	guided.act(button, order(), { frappe, frm });
	assert.deepEqual(done, [["mapped", MAKE]]);
	frm.cscript.make_delivery_note_based_on_delivery_date = (reserved) => done.push(["create", reserved]);
	guided.act(button, order(), { frappe, frm });
	assert.deepEqual(done[1], ["create", true]);
	// On the order's own page, and on the form of another document, it is the same function by name.
	guided.act(button, order(), { frappe });
	Object.assign(frm, { doctype: "Delivery Note", doc: { name: "DN-7" } });
	guided.act(button, order(), { frappe, frm });
	assert.deepEqual(done.slice(2), [["mapped", MAKE, "SO-7"], ["mapped", MAKE, "SO-7"]]);
});

test("after a failed delivery, sending again asks for the day and keeps the Shipment; booking back is ERPNext's own return", () => {
	const { done, frappe, frm } = desk();
	frappe.prompt = (fields, yes) => (done.push(["prompt", fields[0].fieldtype, fields[0].label]), yes({ day: "2026-12-29" }));
	const again = { action: "send_again", label: "Send it again", doctype: "Shipment", name: "SHIP-7", ask_day: "Which day does the courier collect it again?" };
	const back = { action: "goods_back", label: "Book the goods back into stock", doctype: "Delivery Note", name: "DN-7", minor: 1 };
	// From the order's page and from a form alike, and also for whoever may not read the store order.
	let reloaded = 0;
	guided.act(again, order({ name: null }), { frappe, reload: () => (reloaded += 1) });
	guided.act(back, order({ name: null }), { frappe, frm });
	assert.deepEqual(done, [
		["prompt", "Date", "Which day does the courier collect it again?"],
		["call", "cetech_commerce_bridge.guided.courier.send_again", { shipment: "SHIP-7", day: "2026-12-29" }],
		["alert", "Done"],
		["mapped", "erpnext.stock.doctype.delivery_note.delivery_note.make_sales_return", "DN-7"],
	]);
	assert.equal(reloaded, 1);
	// Without a Shipment to send again, nothing is asked.
	guided.act({ action: "send_again", label: "Send it again" }, order(), { frappe });
	assert.equal(done.length, 4);
	// Sending again is the dark button; booking back and opening the failed Shipment are light.
	const html = guided.cardHtml({ title: "The delivery failed", buttons: [again, back] });
	assert.equal(html.split("sg-btn primary").length - 1, 1);
});

test("on a Shipment's form, how the delivery ended is one field set and the form's own save, asked first", async () => {
	const { done, frappe, frm } = desk();
	frm.set_value = (field, value) => (done.push(["set", field, value]), Promise.resolve());
	frm.save_or_update = () => done.push(["save_or_update"]);
	const arrived = { action: "set_here", field: "tracking_status", value: "Delivered", label: "The customer has the goods", confirm: "Say that the customer has the goods?" };
	await guided.act(arrived, order({ name: null }), { frappe, frm });
	assert.deepEqual(done, [["confirm", "Say that the customer has the goods?"], ["set", "tracking_status", "Delivered"], ["save_or_update"]]);
	// Away from a form there is nothing to set.
	guided.act(arrived, order(), { frappe });
	assert.equal(done.length, 3);
});

test("a step opens its record and changes nothing; one without a record says so", () => {
	const { done, frappe } = desk();
	guided.clicked(at({ act: "sg-step", step: "sales_order" }), order(), { frappe });
	guided.clicked(at({ act: "sg-step", step: "order" }), order(), { frappe });
	guided.clicked(at({ act: "sg-step", step: "ready" }), order(), { frappe });
	assert.deepEqual(done, [
		["route", "Form", "Sales Order", "SO-7"],
		["route", "store-home", "order", "s-o-7"],
		["alert", "This step has no record that you can open yet."],
	]);
});

test("back goes to the step before, and return to the list the order was opened from", () => {
	const { done, frappe } = desk();
	guided.clicked(at({ act: "sg", sg: "back" }), order(), { frappe });
	guided.clicked(at({ act: "sg", sg: "queue" }), order(), { frappe });
	assert.deepEqual(done, [
		["route", "store-home", "order", "s-o-7"],
		["route", "store-home", "orders", "submit"],
	]);
	// Opened from Waiting to be collected, in this tab: that list is the one to return to.
	const kept = {};
	globalThis.sessionStorage = { getItem: (key) => kept[key] || null, setItem: (key, value) => (kept[key] = value) };
	try {
		guided.remember("s-o-7", "collect");
		assert.deepEqual(guided.queueOf(order()), { key: "collect", label: "Waiting to be collected", route: "orders/collect" });
		assert.equal(guided.queueOf(order({ name: "s-o-8" })).key, "submit");
		guided.remember("s-o-7", "not-a-list");
		assert.equal(guided.queueOf(order()).key, "submit");
	} finally {
		delete globalThis.sessionStorage;
	}
});

test("a group of documents opens each in one press and says how many are not shown", () => {
	const row = { title: "Order 7: check and book the payment", line: "Shop · paid on 1 Dec", end: "GHS 5.00", doctype: "Payment Entry", name: "ACC-PAY-7" };
	const html = guided.tasksHtml({ key: "book", title: "Payments to book", note: "Each is a draft.", count: 3, rows: [row] });
	assert.match(html, /href="\/desk\/payment-entry\/ACC-PAY-7"/);
	assert.match(html, /data-act="sg-open" data-doctype="Payment Entry" data-name="ACC-PAY-7"/);
	assert.match(html, /The first 1 are shown\./);
	const { done, frappe } = desk();
	guided.clicked(at({ act: "sg-open", doctype: "Payment Entry", name: "ACC-PAY-7" }), null, { frappe });
	assert.deepEqual(done, [["route", "Form", "Payment Entry", "ACC-PAY-7"]]);
});

test("the order's page shows its path over the one next action, and its rows say what comes next", () => {
	const data = { name: "s-o-7", number: "7", shop: "Shop", placed: "1 Dec", next: { tone: "blue", title: "Old", buttons: [] }, lines: [], money: [], total: "GHS 5.00", customer: {}, delivery: {}, papers: [], path: order() };
	const html = page.orderHtml(data);
	assert.ok(html.indexOf("sg-what") < html.indexOf("cb-next") && html.indexOf("cb-next") < html.indexOf("sg-ways"));
	assert.match(html, /‹ Return to Sales Orders to check/);
	assert.match(html, /class="cb-does">Submitting holds the goods\./);
	assert.ok(!html.includes(">Old<"));
	assert.equal(html.match(/Return to Sales Orders to check/g).length, 1);
	const row = { name: "s-o-7", number: "7", customer: "Ama", shop: "Shop", placed: "1 Dec", total: "GHS 5.00", state: { label: "Sales Order made", tone: "green" } };
	const mine = page.ordersHtml({ group: "", search: "", rows: [Object.assign({ todo: { words: "Check and submit the Sales Order", mine: true } }, row)] });
	assert.match(mine, /class="cb-todo mine">Next: Check and submit the Sales Order</);
	const theirs = page.ordersHtml({ group: "", search: "", rows: [Object.assign({ todo: { words: "Check the Sales Order Someone with the Sales User role does this.", mine: false } }, row)] });
	assert.match(theirs, /class="cb-todo">Check the Sales Order Someone/);
	// A page drawn without the order's path is as it was.
	delete data.path;
	assert.match(page.orderHtml(data), /‹ Orders</);
});

test("the order's own page names the order once: its heading does, the line under it says whose it is", () => {
	const html = guided.topHtml(order(), { named: true, placed: "20 Nov, 08:00" });
	const what = html.slice(html.indexOf('<p class="sg-what">'), html.indexOf("</p>", html.indexOf('<p class="sg-what">')));
	assert.ok(!what.includes("<strong>"), what);
	assert.ok(!what.includes("Order " + order().number), what);
	assert.ok(what.includes(order().company), what);
	assert.ok(what.includes("ordered 20 Nov, 08:00"), what);
	// An ERPNext form has no such heading: there the line names the order.
	assert.ok(guided.topHtml(order()).includes("<strong>Order " + order().number + "</strong>"));
});
