// Small things from the staff guide's walk of 30 Nov 2026 (item 13).
const test = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");

global.frappe = { ui: { form: { on() {} } } };

const APP_DIR = path.resolve(__dirname, "..", "..");
const DOCTYPES = path.join(APP_DIR, "commerce_bridge", "doctype");
const market = require(path.join(DOCTYPES, "bridge_market", "bridge_market.js"));

function meta(doctype) {
	return JSON.parse(fs.readFileSync(path.join(DOCTYPES, doctype, `${doctype}.json`), "utf8"));
}

// Frappe shows a box when its depends_on, read as JavaScript about the record, is true.
function shown(definition, fieldname, doc) {
	const rule = definition.fields.find((field) => field.fieldname === fieldname).depends_on || "";
	return rule ? Boolean(new Function("doc", `return (${rule.replace(/^eval:/, "")});`)(doc)) : true;
}

test("a WoodMart price line shows no B2BKing Group 0", () => {
	const line = meta("bridge_store_price_line");
	assert.equal(shown(line, "b2bking_group", { source: "WoodMart Quantity Discount", b2bking_group: 0 }), false);
	assert.equal(shown(line, "b2bking_group", { source: "B2BKing Group Price", b2bking_group: 49242 }), true);
	const customer = meta("bridge_store_customer");
	assert.equal(shown(customer, "b2bking_group", { b2bking_group: 0 }), false);
	assert.equal(shown(customer, "b2bking_group", { b2bking_group: 49242 }), true);
});

test("a new market's currency starts empty, so a person chooses it", () => {
	assert.equal(market.startsEmpty({ __islocal: 1, currency: "INR" }, "INR"), true);
	assert.equal(market.startsEmpty({ currency: "INR" }, "INR"), false, "a saved market keeps its currency");
	assert.equal(market.startsEmpty({ __islocal: 1, currency: "GHS" }, "INR"), false, "one chosen on purpose stays");
	const set = [];
	global.frappe = {
		ui: { form: { on() {} } },
		defaults: { get_user_default: (key) => (key === "currency" ? "INR" : null) },
	};
	const frm = { doc: { name: "new-bridge-market-1", __islocal: 1, currency: "INR" }, set_value: (field, value) => set.push([field, value]) };
	market.start_currency_empty(frm);
	assert.deepEqual(set, [["currency", ""]]);
	// Once for each new market: a person who chooses the site's currency on purpose keeps it.
	frm.doc.currency = "INR";
	market.start_currency_empty(frm);
	assert.deepEqual(set, [["currency", ""]]);
});

test("the market's form empties the currency when it is drawn, after Frappe fills its defaults", () => {
	// Seen on screen, 30 Nov 2026: Frappe 16 fills a new record's defaults after onload, so a
	// currency emptied on onload came back. The form does it on refresh.
	const handlers = {};
	global.frappe = { ui: { form: { on: (doctype, events) => (handlers[doctype] = events) } } };
	delete require.cache[require.resolve(path.join(DOCTYPES, "bridge_market", "bridge_market.js"))];
	require(path.join(DOCTYPES, "bridge_market", "bridge_market.js"));
	assert.equal(typeof handlers["Bridge Market"].refresh, "function");
	assert.equal(handlers["Bridge Market"].onload, undefined);
});

test("the stock docs name the button as the screen does", () => {
	const docs = fs.readFileSync(path.join(APP_DIR, "..", "docs", "STOCK.md"), "utf8");
	const page = fs.readFileSync(path.join(DOCTYPES, "bridge_store_connection", "bridge_store_connection.js"), "utf8");
	assert.ok(page.includes('translate("Send stock figures now")'));
	assert.ok(docs.includes("**Send stock figures now**"));
	assert.ok(!docs.includes("Sending stock figures now"));
});
