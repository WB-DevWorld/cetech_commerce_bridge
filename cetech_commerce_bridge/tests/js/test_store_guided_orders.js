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
	const frm = { doctype: "Sales Order", doc: { name: "SO-7" }, savesubmit: () => done.push(["submit"]), save: () => done.push(["save"]), cscript: {} };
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

test("where the goods go stands above the press, with a number to ring, and nothing is read as markup", () => {
	const to = { way: "To a bus station", when: null, place: "Example Town", phone: "+233 20 000 0000", note: "Old Market <b>station</b>" };
	const html = guided.bannerHtml(Object.assign(order(), { where_to: to }));
	assert.match(html, /Where it goes: <strong>To a bus station<\/strong> · Example Town · <a href="tel:\+233200000000">\+233 20 000 0000<\/a>/);
	assert.match(html, /The customer wrote: Old Market &lt;b&gt;station&lt;\/b&gt;/);
	assert.ok(html.indexOf("sg-where") < html.indexOf("sg-btn primary"));
	const gift = guided.bannerHtml(Object.assign(order(), { where_to: { way: "Same day", who: "Esi <i>", place: "Adum 7", phone: "020", phone_of: "Kojo & Co" } }));
	assert.match(gift, /<strong>Same day<\/strong> · for Esi &lt;i&gt; · Adum 7 · <a href="tel:020">020<\/a> \(the number of Kojo &amp; Co, who ordered\)/);
	const two = guided.phoneHtml("0244 123 456/0200123456");
	assert.equal(two, '<a href="tel:0244123456">0244 123 456</a> / <a href="tel:0200123456">0200123456</a>');
	assert.equal(guided.phoneHtml("024,412,3456"), '<a href="tel:0244123456">024,412,3456</a>');
	assert.doesNotMatch(guided.phoneHtml("0244123456/<b>0200123456"), /<b>/);
	assert.ok(!gift.includes("Print the paper"));
	const paper = guided.bannerHtml(Object.assign(order(), { where_to: { way: "Same day", paper: "/printview?name=DN-1&format=Parcel+paper" } }));
	assert.match(paper, /<a href="\/printview\?name=DN-1&amp;format=Parcel\+paper" target="_blank" rel="noopener">Print the paper for the parcel<\/a>/);
	const none = guided.bannerHtml(order());
	assert.ok(!none.includes("sg-where") && !none.includes("Where it goes"));
	const noteOnly = guided.bannerHtml(Object.assign(order(), { where_to: { note: "Ring twice" } }));
	assert.ok(!noteOnly.includes("Where it goes") && noteOnly.includes("Ring twice"));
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
	frappe.call = (options) => options.callback({ message: order() });
	guided.clicked(at({ act: "sg", sg: "next:0" }), order(), { frappe, frm });
	guided.act({ action: "save_here", label: "Save the draft Delivery Note" }, order(), { frappe, frm });
	assert.deepEqual(done, [["submit"], ["save"]]);
});

test("a form left open while the customer cancels submits nothing: the order is looked at once more first", () => {
	const { done, frappe, frm } = desk();
	const said = [];
	const asked = [];
	frappe.show_alert = (alert) => said.push(alert.message);
	const stopped = order({ next: { title: "Cancel it at the shop", buttons: [] }, also: [] });
	frappe.call = (options) => (asked.push([options.method, options.args]), options.callback({ message: stopped }));
	guided.clicked(at({ act: "sg", sg: "next:0" }), order(), { frappe, frm });
	assert.deepEqual(asked, [["cetech_commerce_bridge.guided.orders.for_document", { doctype: "Sales Order", name: "SO-7" }]]);
	assert.deepEqual(done, []);
	assert.deepEqual(said, ["Something changed since you opened this. Read what comes next now."]);
	// The line itself is gone, say because the document was deleted: nothing is submitted either.
	frappe.call = (options) => options.callback({});
	guided.clicked(at({ act: "sg", sg: "next:0" }), order(), { frappe, frm });
	assert.deepEqual(done, []);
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
	const MAKE = "cetech_commerce_bridge.guided.once.pack";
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
		["mapped", "cetech_commerce_bridge.guided.once.goods_back", "DN-7"],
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
	frm.set_value = (values) => (done.push(["set", values]), Promise.resolve());
	frm.save_or_update = () => done.push(["save_or_update"]);
	const arrived = { action: "set_here", field: "tracking_status", value: "Delivered", label: "The customer has the goods", confirm: "Say that the customer has the goods?" };
	await guided.act(arrived, order({ name: null }), { frappe, frm });
	assert.deepEqual(done, [["confirm", "Say that the customer has the goods?"], ["set", { tracking_status: "Delivered" }], ["save_or_update"]]);
	// Away from a form there is nothing to set.
	guided.act(arrived, order(), { frappe });
	assert.equal(done.length, 3);

	// What was done with a claim is asked in a window and written into its own field with the rest.
	done.length = 0;
	frm.doc.resolution_details = "Seen";
	frappe.prompt = (fields, answered, title, label) => {
		done.push(["prompt", fields[0].default, title, label]);
		answered({ words: "Replaced" });
	};
	const settled = { action: "set_here", field: "status", value: "Closed", also: { resolved_by: "a@b.test" }, asks_into: "resolution_details", ask: "What was done?", label: "Say that it is settled" };
	await guided.act(settled, order({ name: null }), { frappe, frm });
	await Promise.resolve();
	assert.deepEqual(done, [
		["prompt", "Seen", "Say that it is settled", "Say that it is settled"],
		["set", { status: "Closed", resolved_by: "a@b.test", resolution_details: "Replaced" }],
		["save_or_update"],
	]);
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

test("a group of documents opens each in one press, and all of them are one press away", () => {
	const row = { title: "Order 7: check and book the payment", line: "Shop · paid on 1 Dec", end: "GHS 5.00", doctype: "Payment Entry", name: "ACC-PAY-7" };
	const html = guided.tasksHtml({ key: "book", title: "Payments to book", note: "Each is a draft.", count: 3, rows: [row] });
	assert.match(html, /href="\/desk\/payment-entry\/ACC-PAY-7"/);
	assert.match(html, /data-act="sg-open" data-doctype="Payment Entry" data-name="ACC-PAY-7"/);
	assert.match(html, /<button type="button" class="cb-btn link" data-go="tasks\/book">See all 3<\/button>/);
	assert.doesNotMatch(guided.tasksHtml({ key: "book", title: "Payments to book", count: 1, rows: [row] }), /See all/);
	// One row of the Dispatch Board speaks for all the packed orders.
	assert.doesNotMatch(guided.tasksHtml({ key: "runs", title: "Dispatch Board", count: 9, rows: [row], counted_in_rows: true }), /See all/);
	const page = guided.tasksPageHtml({ key: "book", title: "Payments to book", note: "Each is a draft.", count: 1, rows: [row] });
	assert.match(page, /data-go="">‹ Return to Orders and Shops<\/button><h1>Payments to book<\/h1>[^]*Each is a draft\.[^]*data-name="ACC-PAY-7"/);
	assert.match(guided.tasksPageHtml({ key: "x", title: "", count: 0, rows: [] }), /Return to Orders and Shops[^]*<h1>Nothing is waiting here<\/h1>[^]*Nothing in this list waits for you now\./);
	const { done, frappe } = desk();
	guided.clicked(at({ act: "sg-open", doctype: "Payment Entry", name: "ACC-PAY-7" }), null, { frappe });
	assert.deepEqual(done, [["route", "Form", "Payment Entry", "ACC-PAY-7"]]);
});

test("from a document opened from its list, the way back is that list, also on what follows it", () => {
	const { frappe } = desk();
	const kept = {};
	globalThis.sessionStorage = { getItem: (key) => kept[key] || null, setItem: (key, value) => (kept[key] = value) };
	const after = [{ doctype: "Sales Invoice", name: "INV-8" }, { doctype: "Delivery Note", name: "DN-9" }].map((dataset) => ({ dataset }));
	const inList = function (data) {
		const row = at(data);
		return Object.assign(row, { closest: () => ({ dataset: { group: "invoices", title: "Customers' invoices" }, querySelectorAll: () => [{ dataset: {} }, row].concat(after) }) });
	};
	const back = { key: "invoices", label: "Customers' invoices", route: "tasks/invoices" };
	try {
		guided.clicked(inList({ act: "sg-open", doctype: "Sales Invoice", name: "INV-7" }), null, { frappe });
		// Not yet: another document opened by its own address knows nothing of the list.
		guided.belongs(order(), "Payment Entry/PAY-1");
		assert.equal(guided.queueOf(order()).key, "submit");
		guided.belongs(order(), "Sales Invoice/INV-7");
		assert.deepEqual(guided.queueOf(order()), back);
		// The next document of the same order leads back there too, and another order does not.
		guided.belongs(order({ number: "8" }), "Payment Entry/PAY-8");
		assert.deepEqual(guided.queueOf(order()), back);
		assert.equal(guided.queueOf(order({ number: "8" })).key, "submit");
		// A row that starts a new document: that one has no name yet.
		guided.clicked(inList({ act: "sg-open", doctype: "Delivery Note", name: "DN-8", make: "app.invoice_for" }), null, { frappe });
		guided.belongs(order({ number: "8" }), "");
		assert.deepEqual(guided.queueOf(order({ number: "8" })), back);
	} finally {
		delete globalThis.sessionStorage;
	}
});

test("once this order is done, the next one of the list is one press away, and goes on from there", async () => {
	const { done, frappe } = desk();
	const kept = {};
	globalThis.sessionStorage = { getItem: (key) => kept[key] || null, setItem: (key, value) => (kept[key] = value) };
	const asked = [];
	let answer = { left: 2, next: { title: "Order 9: write the customer's invoice", doctype: "Delivery Note", name: "DN-9", make: "app.invoice_for" } };
	globalThis.frappe = Object.assign(frappe, { call: (what) => (asked.push(what), Promise.resolve({ message: answer })) });
	const place = { isConnected: true, innerHTML: "" };
	const own = { classList: { remove: (name) => lightened.push(name) } };
	const lightened = [];
	const form = { querySelector: (css) => (css === ".sg-following" ? place : null), querySelectorAll: () => [own] };
	try {
		// Nobody came from a list: nothing is asked.
		guided.askNext(order(), form);
		assert.equal(asked.length, 0);
		const row = at({ act: "sg-open", doctype: "Sales Invoice", name: "INV-7" });
		const rows = [row, { dataset: { doctype: "Sales Invoice", name: "INV-8" } }, { dataset: { doctype: "Delivery Note", name: "DN-9" } }, { dataset: { doctype: "Delivery Note", name: "DN-10" } }];
		guided.clicked(Object.assign(row, { closest: () => ({ dataset: { group: "invoices", title: "Customers' invoices" }, querySelectorAll: () => rows }) }), null, { frappe });
		const path = order({ next: { title: "It waits for the storekeeper", buttons: [] } });
		guided.belongs(path, "Sales Invoice/INV-7");
		guided.askNext(path, form);
		await new Promise(setImmediate);
		assert.equal(asked[0].args.group, "tasks/invoices");
		assert.equal(asked[0].args.record, "Sales Invoice/INV-7");
		assert.deepEqual(JSON.parse(asked[0].args.following), ["Sales Invoice/INV-8", "Delivery Note/DN-9", "Delivery Note/DN-10"]);
		assert.match(place.innerHTML, /class="sg-btn primary" data-act="sg" data-sg="following">Next: Order 9: write the customer&#39;s invoice<[^]*2 more wait in Customers&#39; invoices\./);
		assert.deepEqual(lightened, ["primary"]);
		done.length = 0;
		guided.clicked(at({ act: "sg", sg: "following" }), path, { frappe });
		assert.deepEqual(done, [["mapped", "app.invoice_for", "DN-9"]]);
		const now = JSON.parse(Object.values(kept)[0]);
		assert.deepEqual([now.record, now.makes, now.following], ["Delivery Note/DN-9", true, ["Delivery Note/DN-10"]]);
		// While something on this order is still this person's, that is the dark button. An empty list says so.
		const pack = order({ next: { title: "Deliver it", work: "stock", buttons: [{ label: "Make its Delivery Note" }] } });
		const list = (route) => ({ label: "Payments to book", route: route });
		assert.match(guided.followingHtml(pack, list("tasks/pack"), answer), /class="sg-btn" data-act="sg" data-sg="following"/);
		pack.next.waits = 1;
		assert.match(guided.followingHtml(pack, list("tasks/pack"), answer), /class="sg-btn primary"/);
		pack.next.waits = 0;
		// Whoever books payments is led to the next payment, also where their login may pack.
		assert.match(guided.followingHtml(pack, list("tasks/book"), answer), /class="sg-btn primary" data-act="sg" data-sg="following"/);
		assert.match(guided.followingHtml(pack, list("orders/submit"), answer), /class="sg-btn primary"/);
		assert.match(guided.followingHtml(pack, list("tasks/book"), { left: 1, next: answer.next }), /The last one in Payments to book\./);
		assert.match(guided.followingHtml(pack, list("tasks/book"), { left: 0, next: null }), /Payments to book: nothing more waits there\./);
		// Still in the list: the page says nothing of a next one.
		answer = null;
		place.innerHTML = "";
		guided.belongs(order({ number: "9" }), "");
		guided.askNext(order({ number: "9" }), form);
		await new Promise(setImmediate);
		assert.equal(place.innerHTML, "");
	} finally {
		delete globalThis.sessionStorage;
		delete globalThis.frappe;
	}
});

test("a row that starts a new document opens it filled in, and a button does the same", () => {
	const make = "app.guided.invoices.invoice_for";
	const row = { title: "Order 7: write the customer's invoice", line: "Shop", doctype: "Delivery Note", name: "DN-7", make: make };
	assert.match(guided.tasksHtml({ key: "invoices", title: "Customers' invoices", count: 1, rows: [row] }), /data-make="app\.guided\.invoices\.invoice_for"/);
	const { done, frappe } = desk();
	guided.clicked(at({ act: "sg-open", doctype: "Delivery Note", name: "DN-7", make: make }), null, { frappe });
	guided.act({ action: "make", method: make, name: "DN-7" }, order(), { frappe });
	assert.deepEqual(done, [["mapped", make, "DN-7"], ["mapped", make, "DN-7"]]);
});

test("a press that is refused because somebody was quicker has the page read again", async () => {
	const { frappe } = desk();
	const read = [];
	frappe.model.open_mapped_doc = () => Promise.reject(new Error("Done already"));
	const again = () => read.push("again");
	guided.clicked(at({ act: "sg-open", doctype: "Delivery Note", name: "DN-7", make: "app.invoice_for" }), null, { frappe, reload: again });
	guided.act({ action: "make", method: "app.invoice_for", name: "DN-7" }, order(), { frappe, reload: again });
	await new Promise((done) => setTimeout(done));
	assert.deepEqual(read, ["again", "again"]);
});

test("a draft payment is put on the order's invoice, and is read again where it is open", () => {
	const button = { action: "payment_to_invoice", name: "ACC-PAY-7" };
	const { done, frappe } = desk();
	frappe.call = (options) => (done.push(["call", options.method.split(".").pop(), options.args]), options.callback({ message: "SINV-7" }));
	guided.act(button, order(), { frappe, frm: { doc: { name: "ACC-PAY-7" } }, reload: () => done.push(["again"]) });
	assert.deepEqual(done, [["call", "take_it_off_the_invoice", { payment: "ACC-PAY-7" }], ["alert", "Done"], ["again"]]);
	done.length = 0;
	guided.act(button, order(), { frappe });
	assert.deepEqual(done.pop(), ["route", "Form", "Payment Entry", "ACC-PAY-7"]);
});

test("a new invoice, credit note or payment is asked about by what it was made from", () => {
	const asked = [];
	globalThis.frappe = { call: (options) => asked.push(options.args) };
	const form = (doctype, doc) => ({
		doctype: doctype,
		doc: doc,
		is_new: () => true,
		layout: { wrapper: { length: 1, children: () => ({ remove: () => {} }) } },
	});
	try {
		const goods = [{ delivery_note: "DN-7", sales_order: "SO-7" }];
		guided.onForm(form("Sales Invoice", { items: goods }));
		guided.onForm(form("Sales Invoice", { items: [{ sales_order: "SO-8" }] }));
		guided.onForm(form("Sales Invoice", { items: goods, is_return: 1, return_against: "SINV-7" }));
		guided.onForm(form("Payment Entry", { references: [{ reference_doctype: "Sales Invoice", reference_name: "SINV-7" }] }));
		// A sale at the till, and a form that nothing was filled into, belong to no order of a shop.
		guided.onForm(form("Sales Invoice", { items: goods, is_pos: 1 }));
		guided.onForm(form("Sales Invoice", { items: [{}] }));
		guided.onForm(form("Payment Entry", {}));
	} finally {
		delete globalThis.frappe;
	}
	assert.deepEqual(asked, [
		{ doctype: "Sales Invoice", name: null, delivery_note: "DN-7" },
		{ doctype: "Sales Invoice", name: null, sales_order: "SO-8" },
		{ doctype: "Sales Invoice", name: null, delivery_note: "DN-7", return_against: "SINV-7" },
		{ doctype: "Payment Entry", name: null, sales_invoice: "SINV-7" },
	]);
});

test("accounts read their part of the shops' orders together, before the goods", () => {
	const task = (key, title) => ({ key, title, count: 1, mine: true, kind: "tasks", rows: [{ title: title + " row", line: "Shop", doctype: "Sales Invoice", name: "X" }] });
	const html = page.homeHtml({ first_name: "Ama", shops: [], sees_orders: true,  lead: "accounts", groups: [task("hand", "Delivery Notes"), task("invoices", "Customers' invoices"), task("book", "Payments to book")] });
	const at = ["Customers&#39; invoices row", "Payments to book row", "Delivery Notes row"].map((words) => html.indexOf(words));
	assert.ok(at.every((place) => place > 0), String(at));
	assert.ok(at[0] < at[2] && at[1] < at[2], String(at));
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

test("a product the shop sold and ERPNext does not have is added with its code and name, and the draft is made", () => {
	const { done, frappe } = desk();
	let opened, again = 0;
	frappe.ui = {
		form: {
			make_quick_entry: (doctype, saved) => {
				opened = [doctype, frappe.route_options];
				saved({ name: "ROPE-9" });
			},
		},
	};
	const button = { action: "add_item", label: "Add it to ERPNext", item: { item_code: "ROPE-9", item_name: "Garden Rope" }, order: "s-o-7" };
	guided.act(button, order(), { frappe, reload: () => (again += 1) });
	assert.deepEqual(opened, ["Item", { item_code: "ROPE-9", item_name: "Garden Rope" }]);
	assert.deepEqual(done, [
		["call", "cetech_commerce_bridge.woocommerce.orders.make_sales_orders", { names: '["s-o-7"]' }],
		["alert", "Done"],
	]);
	assert.equal(again, 1);
});

test("the order or the product at the shop opens in a tab of its own, and only a web address does", () => {
	const { frappe } = desk();
	const seen = [];
	globalThis.open = (...given) => seen.push(given);
	try {
		guided.act({ action: "shop", url: "https://shop.example.com/wp-admin/post.php?post=7&action=edit" }, order(), { frappe });
		guided.act({ action: "shop", url: "javascript:alert(1)" }, order(), { frappe });
		guided.act({ action: "shop" }, order(), { frappe });
	} finally {
		delete globalThis.open;
	}
	assert.deepEqual(seen, [["https://shop.example.com/wp-admin/post.php?post=7&action=edit", "_blank", "noopener,noreferrer"]]);
});

test("a press after which there is still no draft Sales Order does not say Done", () => {
	const { done, frappe } = desk();
	const press = { action: "post", method: "some.press", args: {} };
	frappe.call = (options) => options.callback({ message: { Made: 0, "Needs a Person": 1 } });
	guided.act(press, order(), { frappe });
	assert.deepEqual(done, [["alert", "No draft Sales Order was made. The order says why."]]);
	frappe.call = (options) => options.callback({ message: { Made: 1 } });
	guided.act(press, order(), { frappe });
	assert.deepEqual(done.at(-1), ["alert", "Done"]);
});

test("a button that leads to the form it stands on goes on to the goods there", () => {
	const { frappe } = desk();
	const seen = [];
	frappe.set_route = (...to) => seen.push(["route", ...to]);
	const change = { action: "open", label: "Change the Sales Order", doctype: "Sales Order", name: "SO-1" };
	const frm = { doctype: "Sales Order", doc: { name: "SO-1", docstatus: 1 }, custom_buttons: { "Update Items": { trigger: (what) => seen.push(["update", what]) } }, scroll_to_field: (field) => seen.push(["scroll", field]) };
	guided.act(change, order(), { frappe, frm });
	guided.act(change, order(), { frappe, frm: { ...frm, custom_buttons: {} } });
	guided.act(change, order(), { frappe, frm: { ...frm, doc: { name: "SO-2" } } });
	guided.act(change, order(), { frappe });
	assert.deepEqual(seen, [["update", "click"], ["scroll", "items"], ["route", "Form", "Sales Order", "SO-1"], ["route", "Form", "Sales Order", "SO-1"]]);
});
