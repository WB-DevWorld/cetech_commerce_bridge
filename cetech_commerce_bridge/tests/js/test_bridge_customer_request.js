const test = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");

global.frappe = { listview_settings: {} };

const APP_DIR = path.resolve(__dirname, "..", "..");
const FOLDER = path.join(APP_DIR, "commerce_bridge", "doctype", "bridge_customer_request");
const form = require(path.join(FOLDER, "bridge_customer_request.js"));
const list = require(path.join(FOLDER, "bridge_customer_request_list.js"));
const meta = JSON.parse(fs.readFileSync(path.join(FOLDER, "bridge_customer_request.json"), "utf8"));
const python = fs.readFileSync(path.join(APP_DIR, "customer_requests.py"), "utf8");
const page = require(path.join(APP_DIR, "commerce_bridge", "page", "store_home", "store_home.js"));
const STATUSES = meta.fields.find((field) => field.fieldname === "status").options.split("\n");

const PLACES = [
	{ warehouse: "Stores - C", title: "Stores", pieces: 3 },
	{ warehouse: "Front Shop - C", title: "Front Shop", pieces: 0 },
	{ warehouse: "Dispatch - C", title: "Dispatch", pieces: 0 },
];

test("the form says where the item is free, naming the chosen shop also when it has none", () => {
	assert.equal(form.whereWords(PLACES, "Front Shop - C"), "Free to sell: 3 at Stores, 0 at Front Shop.");
	assert.equal(form.whereWords(PLACES, ""), "Free to sell: 3 at Stores.");
	assert.equal(form.whereWords([PLACES[1]], "Front Shop - C"), "None of it is free to sell at any shop or store of this company.");
	assert.equal(form.whereWords([], ""), "None of it is free to sell at any shop or store of this company.");
});

test("goods that wait to be checked or are on the road are not called free to sell", () => {
	const waiting = [
		{ warehouse: "Arrivals - C", title: "Goods Received, To Check", pieces: 2, wait: "check" },
		{ warehouse: "Road - C", title: "In Transit", pieces: 5, wait: "road" },
	];
	assert.equal(
		form.whereWords([...PLACES, ...waiting], ""),
		"Free to sell: 3 at Stores. Came and still to be checked: 2 at Goods Received, To Check. On the road: 5 at In Transit."
	);
	assert.equal(
		form.whereWords([PLACES[1], waiting[0]], "Front Shop - C"),
		"None of it is free to sell at any shop or store of this company. Came and still to be checked: 2 at Goods Received, To Check."
	);
});

test("what customers already wait for is said with numbers that agree with their words", () => {
	assert.deepEqual(form.askedWords({ customers: 1, waiting: 2, on_draft: 2, coming: 0 }), ["1 customer already waits for 2.", "On a draft Material Request: 2."]);
	assert.deepEqual(form.askedWords({ customers: 3, waiting: 7.5, on_draft: 0, coming: 4 }), ["3 customers already wait for 7.5.", "Asked for or on order in ERPNext: 4."]);
	assert.deepEqual(form.askedWords({ customers: 0, waiting: 0, on_draft: 0, coming: 0 }), ["Nobody else waits for it, and none is asked for or on order."]);
});

test("a shop's name is never read as markup", () => {
	const html = form.html([{ warehouse: "x", title: "<b>Stores</b>", pieces: 1 }], null, "x");
	assert.ok(!html.includes("<b>Stores") && html.includes("&lt;b&gt;Stores"));
});

test("the buttons fit where the request stands", () => {
	assert.deepEqual(form.offered({ __islocal: 1, status: "New" }), []);
	assert.deepEqual(form.offered({ status: "In stock, tell the customer" }), ["Customer Told", "Close Without Goods"]);
	assert.deepEqual(form.offered({ status: "Arrived, tell the customer" }), ["Customer Told", "Close Without Goods"]);
	assert.deepEqual(form.offered({ status: "On a Material Request" }), ["Close Without Goods"]);
	assert.deepEqual(form.offered({ status: "Waits for the product to be added" }), ["Close Without Goods"]);
	assert.deepEqual(form.offered({ status: "Customer told" }), []);
	assert.deepEqual(form.offered({ status: "Closed without goods" }), []);
});

test("the form offers every shop and store, and items that can be asked for", () => {
	assert.deepEqual(form.filters("warehouse"), { is_group: 0, disabled: 0, is_rejected_warehouse: 0 });
	assert.deepEqual(form.filters("item"), { disabled: 0, has_variants: 0 });
	assert.equal(form.filters("note"), null);
});

// A form whose boxes can be set, and a server that knows two shops of two companies.
function shops(doc, last) {
	const of = { "Stores - CB": "Consolidated Businesses", "Stores - CETECH": "CETECH Ghana" };
	const frappe = {
		session: { user: "ama@example.test" },
		asked: [],
		db: {
			get_value: (_doctype, name) => Promise.resolve({ message: { company: of[name] } }),
			get_list: (doctype, query) => (frappe.asked.push([doctype, query.filters.owner]), Promise.resolve(last ? [{ warehouse: last }] : [])),
		},
	};
	const frm = {
		doc: Object.assign({}, doc),
		is_new: () => true,
		set_value: (field, value) => ((frm.doc[field] = value), Promise.resolve()),
	};
	return { frappe: frappe, frm: frm };
}

test("the shop is chosen and its company follows, never the other way round", async () => {
	const here = shops({ warehouse: "Stores - CB", company: "CETECH Ghana" });
	await form.company_follows(here.frm, here.frappe);
	assert.deepEqual(here.frm.doc, { warehouse: "Stores - CB", company: "Consolidated Businesses" });
	// The company box then changes too: the shop fits it and stays.
	await form.shop_follows(here.frm, here.frappe);
	assert.equal(here.frm.doc.warehouse, "Stores - CB");
	// A company chosen by hand takes a shop of another one out of the box.
	here.frm.doc.company = "CETECH Ghana";
	await form.shop_follows(here.frm, here.frappe);
	assert.deepEqual(here.frm.doc, { warehouse: null, company: "CETECH Ghana" });
	await form.company_follows(here.frm, here.frappe);
	assert.equal(here.frm.doc.company, "CETECH Ghana");
});

test("a new request starts with the shop of the last one this person wrote down", async () => {
	const again = shops({}, "Stores - CB");
	await form.same_shop_again(again.frm, again.frappe);
	assert.equal(again.frm.doc.warehouse, "Stores - CB");
	assert.deepEqual(again.frappe.asked, [["Bridge Customer Request", "ama@example.test"]]);
	// A shop that is there already, and a request that is saved, are left alone.
	const chosen = shops({ warehouse: "Stores - CETECH" }, "Stores - CB");
	await form.same_shop_again(chosen.frm, chosen.frappe);
	assert.equal(chosen.frm.doc.warehouse, "Stores - CETECH");
	const saved = shops({}, "Stores - CB");
	saved.frm.is_new = () => false;
	await form.same_shop_again(saved.frm, saved.frappe);
	assert.equal(saved.frm.doc.warehouse, undefined);
	const first = shops({});
	await form.same_shop_again(first.frm, first.frappe);
	assert.equal(first.frm.doc.warehouse, undefined);
});

test("pressing a button calls the server and shows only what it answered", () => {
	const called = [];
	const shown = [];
	const added = {};
	const frappe = {
		call: (options) => {
			called.push([options.method, options.args]);
			options.callback({ message: { status: "Closed without goods", said: "2 taken off the draft Material Request MR-1." } });
		},
		msgprint: (text) => shown.push(text),
		prompt: (fields, done) => done({ why: "Bought it elsewhere" }),
	};
	const frm = {
		doc: { name: "ASK-00001", status: "On a Material Request" },
		reloaded: 0,
		add_custom_button: (label, work) => {
			added[label] = work;
			return { addClass: () => {} };
		},
		reload_doc() {
			this.reloaded += 1;
		},
	};
	form.buttons(frm, frappe);
	assert.deepEqual(Object.keys(added), ["Close Without Goods"]);
	added["Close Without Goods"]();
	assert.deepEqual(called, [["cetech_commerce_bridge.customer_requests.close_without_goods", { name: "ASK-00001", why: "Bought it elsewhere" }]]);
	assert.deepEqual(shown, ["2 taken off the draft Material Request MR-1."]);
	assert.equal(frm.reloaded, 1);
});

test("the list shows every status the record type has, and green where the goods are here", () => {
	assert.deepEqual(Object.keys(list.COLOURS), STATUSES);
	for (const status of STATUSES) {
		assert.ok(python.includes(`"${status}"`), status);
		assert.equal(list.indicator(status)[1] === "green", /tell the customer$/.test(status), status);
	}
	assert.deepEqual(list.indicator("On a Material Request", (text) => text), ["On a Material Request", "blue", "status,=,On a Material Request"]);
	assert.equal(typeof global.frappe.listview_settings["Bridge Customer Request"].get_indicator, "function");
});

test("the simple page offers the request only to somebody who may write one down", () => {
	const home = (more) => Object.assign({ first_name: "Ama", groups: [], shops: [], sees_orders: false, sees_products: false }, more);
	assert.ok(!page.homeHtml(home()).includes("A customer asks"));
	const html = page.homeHtml(home({ takes_requests: true }));
	assert.match(html, /data-act="ask"><strong>A customer asks for something we do not have/);
	assert.match(html, /data-act="asked"><strong>What customers asked for/);
	const tell = { key: "tell", title: "Customers to tell", note: "Their goods are here.", count: 4, rows: [], mine: true, kind: "list", list: "Bridge Customer Request", filters: {} };
	const counted = page.homeHtml(home({ takes_requests: true, groups: [tell] }));
	assert.match(counted, /data-list="tell"/);
	assert.match(counted, /Customers to tell<\/span>.*<span class="cb-count">4 /);
});

test("a line the shop answers for itself has its own button, and not the coloured one", () => {
	for (const status of ["In stock, the shop tells its customers", "Arrived, the shop tells its customers"]) {
		assert.deepEqual(form.offered({ status: status }), ["The Shop Has Told Them", "Close Without Goods"]);
		assert.equal(list.indicator(status)[1], "purple", status);
	}
	const called = [];
	const coloured = [];
	const asked = [];
	const added = {};
	const frappe = {
		call: (options) => {
			called.push([options.method, options.args]);
			options.callback({ message: { status: "Customer told" } });
		},
		confirm: (question, yes) => {
			asked.push(question);
			yes();
		},
		msgprint: () => assert.fail("nothing to show"),
	};
	const frm = {
		doc: { name: "ASK-00007", status: "Arrived, the shop tells its customers", customers: 3 },
		reloaded: 0,
		add_custom_button: (label, work) => {
			added[label] = work;
			return { addClass: (name) => coloured.push([label, name]) };
		},
		reload_doc() {
			this.reloaded += 1;
		},
	};
	form.buttons(frm, frappe);
	assert.deepEqual(Object.keys(added), ["The Shop Has Told Them", "Close Without Goods"]);
	assert.deepEqual(coloured, []);
	// Nothing is said to the server before the person has answered the question.
	assert.deepEqual(called, []);
	added["The Shop Has Told Them"]();
	assert.match(asked[0], /Has the shop told its customers\?/);
	assert.deepEqual(called, [["cetech_commerce_bridge.customer_requests.customer_told", { name: "ASK-00007" }]]);
	assert.equal(frm.reloaded, 1);
});

test("the form says plainly that nobody here has to ring anyone for a shop's line", () => {
	const field = (name) => meta.fields.find((row) => row.fieldname === name);
	assert.match(field("shop_tells_hint").options, /nobody here has to ring anyone/);
	assert.equal(field("shop_tells_hint").depends_on, "eval:doc.customers");
	assert.equal(meta.field_order[0], "shop_tells_hint");
	// The boxes for one customer's name and contact are not shown empty on such a line.
	for (const name of ["customer_name", "phone", "email"]) {
		assert.equal(field(name).depends_on, `eval:!doc.customers || doc.${name}`);
	}
	assert.ok(!field("customer_name").reqd);
	assert.equal(field("customer_name").mandatory_depends_on, "eval:!doc.customers && !doc.details_erased_on");
});

// Seen on the practice system, 26 Dec 2026: a sales login pressed "Add the product" under What the
// Customer Asked For and met "Not permitted". Since 27 Dec whoever adds products sees the request on
// their own page, so the form sends nobody anywhere.
test("the hint about a new product says what happens after saving, and sends nobody anywhere", () => {
	const field = (name) => meta.fields.find((row) => row.fieldname === name);
	const hint = field("new_product_hint");
	assert.match(hint.options, /write what the customer asked for, and save/);
	assert.match(hint.options, /this request goes on by itself/);
	assert.ok(!/<a |href/.test(hint.options), hint.options);
	assert.equal(hint.depends_on, "eval:!doc.item && !doc.new_product");
	assert.equal(field("new_product").read_only, 1, "the rules set it, nobody types it");
});
