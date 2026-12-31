const test = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");

const ROOT = path.resolve(__dirname, "..", "..");
const runs = require(path.join(ROOT, "public", "js", "store_guided_runs.js"));

const order = (more) =>
	Object.assign(
		{
			delivery_note: "DN-1",
			title: "Order 12",
			customer: "Ama <Test>",
			customer_id: "Ama <Test>",
			goods: "2 x Drill",
			where: "1 Test Road, Accra",
			address: "Ama-Shipping",
			phone: "",
			to_collect: 0,
			to_collect_words: "",
			came_back: "",
		},
		more
	);

const board = (more) =>
	Object.assign(
		{
			count: 1,
			orders: [order()],
			riders: [{ name: "DRI-1", label: "Kofi" }],
			vehicle: true,
			couriers: ["Yango"],
			may_ship: true,
			pickup_address: true,
			takes_cash: true,
			runs: [],
			handed: [],
		},
		more
	);

const page = (more) =>
	Object.assign(
		{
			trip: "TRIP-1",
			docstatus: 1,
			rider: "Kofi",
			phone: "",
			left_on: "27 Dec, 10:00",
			link_until: null,
			asks_code: true,
			takes_cash: true,
			stock: true,
			drops: [
				{ delivery_note: "DN-1", title: "Order 12", customer: "Ama", where: "1 Test Road", phone: "024 1", goods: "2 x Drill", code: "4321", to_collect: 60, to_collect_words: "GHS 60.00", state: "open", words: "", unpaid: "" },
			],
			next: { tone: "blue", title: "With the rider", why: "", buttons: [] },
		},
		more
	);

const dark = (html) => (html.match(/<button[^>]*class="cb-btn primary"[^>]*>([^<]*)/g) || []).map((one) => one.replace(/^[^>]*>/, ""));

test("nothing is asked on the board before an order is ticked, and then one dark button names what it makes", () => {
	const nothing = { notes: [], who: "" };
	assert.equal(runs.takeHtml(board(), nothing), "");
	const html = runs.boardHtml(board(), nothing);
	assert.match(html, /Ama &lt;Test&gt;/);
	assert.doesNotMatch(html, /<Test>/);
	assert.deepEqual(dark(html), []);

	assert.deepEqual(dark(runs.takeHtml(board(), { notes: ["DN-1"], who: "" })), []);
	assert.deepEqual(dark(runs.takeHtml(board(), { notes: ["DN-1"], who: "rider:DRI-1" })), ["Make the run of Kofi"]);
	assert.deepEqual(dark(runs.takeHtml(board(), { notes: ["DN-1"], who: "courier:Yango" })), ["Make its Shipment for Yango"]);
	// The only one who can take them is chosen already.
	assert.deepEqual(dark(runs.takeHtml(board({ couriers: [] }), { notes: ["DN-1"], who: "" })), ["Make the run of Kofi"]);
});

test("an order without an address has a way on and no button that ERPNext only refuses", () => {
	const data = board({ orders: [order({ address: "", where: "" })] });
	assert.match(runs.boardHtml(data, { notes: [], who: "" }), /data-run="open" data-doctype="Customer" data-name="Ama &lt;Test&gt;"/);
	const html = runs.takeHtml(data, { notes: ["DN-1"], who: "rider:DRI-1" });
	assert.deepEqual(dark(html), []);
	assert.match(html, /No address yet: Order 12/);
});

test("who may not make a Shipment is offered no courier, and money nobody would collect is said first", () => {
	const html = runs.takeHtml(board({ may_ship: false }), { notes: ["DN-1"], who: "rider:DRI-1" });
	assert.match(html, /only a Stock Manager may make a Shipment/);
	assert.doesNotMatch(html, /Yango/);

	const unpaid = board({ orders: [order({ to_collect: 60, to_collect_words: "GHS 60.00" })] });
	assert.match(runs.takeHtml(unpaid, { notes: ["DN-1"], who: "courier:Yango" }), /Not paid yet: Order 12: GHS 60\.00\. A courier takes no money for us/);
	assert.doesNotMatch(runs.takeHtml(unpaid, { notes: ["DN-1"], who: "rider:DRI-1" }), /Not paid yet/);
	assert.match(runs.takeHtml(Object.assign(unpaid, { takes_cash: false }), { notes: ["DN-1"], who: "rider:DRI-1" }), /Our riders take no cash/);
});

test("the order that somebody came for is ticked, and one that waits no longer is not", () => {
	const html = runs.pageHtml(["store-home", "runs", "DN-1,DN-GONE"], board());
	assert.match(html, /data-run-note="DN-1" checked/);
	assert.match(html, /Who takes this order\?/);
	assert.doesNotMatch(runs.pageHtml(["store-home", "runs"], board({ orders: [order({ delivery_note: "DN-2" })] })), / checked/);
});

test("a run shows the rider's link once, and until it is sent there is no other thing to press", () => {
	const html = runs.runHtml(page({ link: "https://erp.example/rider?run=abc", whatsapp: "https://wa.me/?text=x" }));
	assert.match(html, /value="https:\/\/erp\.example\/rider\?run=abc"/);
	assert.doesNotMatch(html, /Say how it went/);
	assert.match(runs.runHtml(page()), /Say how it went/);
	// Accounts look at the run for its cash: the code and the presses of the shop are not theirs.
	const accounts = runs.runHtml(page({ stock: false }));
	assert.doesNotMatch(accounts, /4321|Say how it went/);
	assert.match(accounts, /Return to Orders and Shops/);
});

test("writing it down for a rider who rings asks why it failed, and never takes an empty box for no cash", () => {
	const saying = (more) => runs.runHtml(page(), Object.assign({ saying: "DN-1" }, more));
	assert.deepEqual(dark(saying({})), []);
	assert.match(saying({ how: "delivered" }), /id="cb-cash"[^>]* required>/);
	assert.match(saying({ how: "delivered" }), /Write 0 if the customer gave nothing/);
	assert.match(saying({ how: "failed" }), /data-run-reason required><option value="" selected>Choose what happened/);
	assert.doesNotMatch(saying({ how: "failed", reason: "0" }), /cb-note/);
	assert.match(saying({ how: "failed", reason: String(runs.REASONS.length - 1) }), /id="cb-note"[^>]* required/);
});

test("money that is still open after the goods arrived is said at the order", () => {
	const drop = Object.assign({}, page().drops[0], { state: "delivered", words: "Delivered on 27 Dec.", unpaid: "GHS 60.00", code: null });
	assert.match(runs.runHtml(page({ drops: [drop] })), /Still to pay: GHS 60\.00/);
});

test("the rider's page gives the same reasons as the shop's", () => {
	const html = fs.readFileSync(path.join(ROOT, "www", "rider.html"), "utf8");
	assert.deepEqual(JSON.parse(html.match(/var REASONS = (\[.*?\]);/)[1]), runs.REASONS);
});

test("a courier's parcel is weighed before its Shipment is made", () => {
	const one = runs.parcelFields([order({ weight: 0 })]);
	assert.deepEqual(one.map((field) => field.fieldname).filter(Boolean), ["weight_0", "count_0"]);
	assert.equal(one[0].default, undefined);
	const two = [order({ weight: 2.5 }), order({ delivery_note: "DN-2", title: "Order 13" })];
	const fields = runs.parcelFields(two);
	assert.deepEqual(fields.filter((field) => field.fieldtype === "Section Break").map((field) => field.label), ["Order 12 · Ama <Test>", "Order 13 · Ama <Test>"]);
	assert.equal(fields.find((field) => field.fieldname === "weight_0").default, 2.5);
	assert.equal(runs.parcels(two, { weight_0: 2.5, count_0: 1, weight_1: 0, count_1: 1 }), null);
	assert.equal(runs.parcels(two, { weight_0: 2.5, count_0: 0, weight_1: 1, count_1: 1 }), null);
	assert.deepEqual(runs.parcels(two, { weight_0: 2.5, count_0: 1, weight_1: "1.2", count_1: 2 }), { "DN-1": { weight: 2.5, count: 1 }, "DN-2": { weight: 1.2, count: 2 } });
});
