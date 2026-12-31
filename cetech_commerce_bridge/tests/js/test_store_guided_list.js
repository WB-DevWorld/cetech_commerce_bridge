const test = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");

const APP = path.resolve(__dirname, "..", "..");
const js = (file) => path.join(APP, "public", "js", file);
const list = require(js("store_guided_list.js"));
const requests = require(js("store_guided_requests.js"));
const form = require(js("store_guided_requests_form.js"));

// The browser's store for one tab.
function tab() {
	const values = {};
	globalThis.sessionStorage = { getItem: (key) => (key in values ? values[key] : null), setItem: (key, value) => (values[key] = String(value)) };
	return values;
}

// The first page as far as this file reads it: a list with its rows.
function page(key, title, records) {
	const seen = [];
	const section = { dataset: { buying: key, title: title } };
	const rows = records.map((record) => ({
		dataset: { record: record },
		closest: (css) => (css === "[data-buying]" ? section : row(record)),
		scrollIntoView: (how) => seen.push(["scroll", record, how.block]),
		focus: () => seen.push(["focus", record]),
	}));
	const row = (record) => rows.find((one) => one.dataset.record === record);
	section.querySelectorAll = () => rows;
	const heard = {};
	const el = {
		contains: () => true,
		addEventListener: (name, run) => (heard[name] = run),
		querySelectorAll: (css) => (css === '[data-buying="' + key + '"] [data-record]' ? rows : []),
	};
	list.listen(el);
	return { el: el, press: (record) => heard.click({ target: row(record) }), seen: seen };
}

const bills = () => page("bills", "Suppliers' bills to write down", ["PR-1", "PR-2", "PR-3"]);

test("a row carries which piece of work it is, and its list by name", () => {
	const row = { title: "Write down the bill", record: "PR-1", action: { kind: "make", method: "m", doctype: "Purchase Receipt", name: "PR-1" } };
	const html = requests.buyingHtml({ key: "bills", title: "Suppliers' bills", count: 1, more: 0, rows: [row] });
	assert.match(html, /data-buying="bills" data-title="[^"]+bills"/);
	assert.match(html, /data-record="PR-1"/);
	assert.ok(!requests.rowHtml({ title: "A request", go: "request/ASK-1" }).includes("data-record"));
});

test("the list follows the work from the row to the last document made for it", () => {
	tab();
	bills().press("PR-1");
	// The bill that nobody saved yet, the saved one, its payment: each names the one before.
	assert.equal(list.of({ name: "new-purchase-invoice-x", __islocal: 1, items: [{ purchase_receipt: "PR-1" }] }).title, "Suppliers' bills to write down");
	assert.equal(list.of({ name: "PINV-1", items: [{ purchase_receipt: "PR-1" }] }).key, "bills");
	assert.equal(list.of({ name: "PAY-1", references: [{ reference_name: "PINV-1" }] }).key, "bills");
	// What was opened another way has no list, and does not get into this one.
	assert.equal(list.of({ name: "PINV-9", items: [{ purchase_receipt: "PR-9" }] }), null);
	assert.equal(list.of({ name: "PAY-9", references: [{ reference_name: "PINV-9" }] }), null);
	assert.equal(list.of({ name: "EMPTY" }), null);
	// Goods without a receipt go to the shelf from their warehouse; goods that went back name the receipt.
	page("shelf", "Goods to check", ["To Check - X"]).press("To Check - X");
	assert.ok(list.of({ name: "STE-1", items: [{ s_warehouse: "To Check - X" }] }));
	page("damaged", "Goods that came damaged", ["PR-4"]).press("PR-4");
	assert.ok(list.of({ name: "PR-5", return_against: "PR-4", items: [] }));
});

test("without a browser store nothing breaks, and no list is named", () => {
	globalThis.sessionStorage = {
		getItem() {
			throw new Error("closed");
		},
		setItem() {
			throw new Error("closed");
		},
	};
	bills().press("PR-1");
	assert.equal(list.of({ name: "PR-1" }), null);
	list.returning();
	list.backAtList({ querySelectorAll: () => assert.fail("nothing to look for") });
});

test("whoever returns by the form's own way is back at the list, once", () => {
	tab();
	const first = bills();
	first.press("PR-2");
	first.seen.length = 0;
	// Coming back through the menu starts at the top.
	list.backAtList(first.el);
	assert.deepEqual(first.seen, []);
	list.returning();
	list.backAtList(first.el);
	assert.deepEqual(first.seen, [
		["scroll", "PR-2", "center"],
		["focus", "PR-2"],
	]);
	list.backAtList(first.el);
	assert.equal(first.seen.length, 2);
	// The piece of work is done and gone: the list's first one is in hand.
	const later = page("bills", "Suppliers' bills to write down", ["PR-3", "PR-4"]);
	list.returning();
	list.backAtList(later.el);
	assert.deepEqual(later.seen.at(-1), ["focus", "PR-3"]);
	// Nothing of that list is left: the page stays at its top.
	list.returning();
	list.backAtList(page("pay", "Suppliers' bills to pay", ["PINV-1"]).el);
});

test("the next one is asked for only after the document is submitted", async () => {
	tab();
	bills().press("PR-1");
	const asked = [];
	const frappe = {
		call: (options) => {
			asked.push(options.args);
			return Promise.resolve({ message: { title: "Bills", left: 2, next: { title: "Write down the bill of B", record: "PR-2" } } });
		},
	};
	const doc = { name: "PINV-1", docstatus: 0, items: [{ purchase_receipt: "PR-1" }] };
	assert.equal(await list.askNext({ doc: doc }, frappe, list.of(doc)), null);
	assert.equal(await list.askNext({ doc: { name: "PINV-7", docstatus: 1 } }, frappe, null), null);
	assert.equal(asked.length, 0);
	doc.docstatus = 1;
	const answer = await list.askNext({ doc: doc }, frappe, list.of(doc));
	assert.equal(answer.next.record, "PR-2");
	assert.deepEqual(asked, [{ group: "bills", record: "PR-1", following: '["PR-2","PR-3"]', made: 1 }]);
	// The record that was pressed, opened itself: the server says whether it still waits.
	await list.askNext({ doc: { name: "PR-1", docstatus: 1 } }, frappe, list.of({ name: "PR-1" }));
	assert.equal(asked[1].made, 0);
});

test("the same goods go first, another kind of work waits on its own list", () => {
	const action = { kind: "make" };
	const first = (doctype, key, has) => list.ownFirst({ doctype: doctype }, { key: key }, has === undefined ? action : has);
	assert.equal(first("Purchase Receipt", "receive"), true); // counted, now to the shelf
	assert.equal(first("Material Request", "check"), true); // passed on, now ordered by the same buyer
	assert.equal(first("Purchase Invoice", "bills"), false); // booked, paid when it is due
	assert.equal(first("Purchase Order", "finish"), false); // placed, received by a storekeeper
	assert.equal(first("Payment Entry", "pay", null), false); // nothing more to do on it
});

test("the next one is named with its goods, and how many wait after it", () => {
	const next = { title: "Receive the goods from <B>", line: "Purchase Order PO-2 · 4 × Hammer" };
	const html = list.nextHtml({ title: "Goods to receive", left: 3, next: next }, true);
	assert.match(html, /btn-primary" data-rq="following">Next: Receive the goods from &lt;B&gt;</);
	assert.match(html, /Purchase Order PO-2 · 4 × Hammer · 3 more wait in Goods to receive\./);
	assert.match(list.nextHtml({ title: "Goods to receive", left: 1, next: next }, false), /btn-default".*The last one in Goods to receive\./);
	assert.match(list.nextHtml({ title: "Goods to receive", left: 0, next: null }, false), /Goods to receive: nothing more waits there\./);
	// The list is not on the page any more, so the way back names the page.
	assert.equal(list.wayBack({ title: "Goods to receive" }).label, "Return to Goods to receive");
	assert.equal(list.wayBack({ title: "Goods to receive" }, true).label, "Return to Orders and Shops");
});

test("going on keeps the rest of the list, and gives it back when it was refused", () => {
	const values = tab();
	bills().press("PR-1");
	const kept = () => JSON.parse(Object.values(values)[0]);
	const undo = list.goOn({ record: "PR-2" });
	assert.deepEqual([kept().record, kept().following, kept().made], ["PR-2", ["PR-3"], []]);
	undo();
	assert.deepEqual([kept().record, kept().following], ["PR-1", ["PR-2", "PR-3"]]);
	// One that came to the list since: nothing that stood on the screen is skipped.
	list.goOn({ record: "PR-9" });
	assert.deepEqual(kept().following, ["PR-2", "PR-3"]);
});

test("the form offers the request and the list as two ways back, and one of them without the other", () => {
	const banner = (go, label) => ({ station: null, about: null, requests: [], more: 0, back: null, task: { title: "Count", action: null }, return: { go: go, label: label } });
	const ways = (html) => Array.from(html.matchAll(/data-go="([^"]*)"( data-list="1")?>([^<]+)</g)).map((found) => [found[1], Boolean(found[2]), found[3]]);
	const receive = { key: "receive", title: "Goods to receive" };
	assert.deepEqual(ways(form.bannerHtml(banner("request/ASK-1", "Return to the request of Ama"), receive)), [
		["request/ASK-1", false, "Return to the request of Ama"],
		["", true, "Return to Goods to receive"],
	]);
	// Several requests behind it lead to their own list: the one the person came from is enough.
	["", "requests/receive"].forEach((go) => assert.deepEqual(ways(form.bannerHtml(banner(go, "Return to a list"), receive)), [["", true, "Return to Goods to receive"]]));
	assert.deepEqual(ways(form.bannerHtml(banner("", "Return to Orders and Shops"), null)), [["", false, "Return to Orders and Shops"]]);
});

test("every list and every kind of document of buying is known here", () => {
	const python = fs.readFileSync(path.join(APP, "guided", "buying.py"), "utf8");
	const groups = Array.from(python.slice(python.indexOf("GROUPS = {"), python.indexOf("# The lists of guided")).matchAll(/^\t"(\w+)":/gm)).map((found) => found[1]);
	const source = fs.readFileSync(js("store_guided_list.js"), "utf8");
	const known = Array.from(source.match(/WORK_OF_LIST = \{([^}]+)\}/)[1].matchAll(/(\w+):/g)).map((found) => found[1]);
	assert.ok(known.every((key) => groups.includes(key)), known.join(", "));
	assert.match(python, /def next_in\(group, record, following=None, made=0\)/);
	assert.match(source, /cetech_commerce_bridge\.guided\.buying\.next_in/);
});
