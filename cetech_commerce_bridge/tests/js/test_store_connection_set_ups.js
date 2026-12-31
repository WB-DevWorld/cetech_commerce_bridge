const test = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");

global.frappe = { ui: { form: { on() {} } } };

const APP = path.resolve(__dirname, "..", "..");
const page = require(path.join(APP, "public", "js", "store_connection_set_ups.js"));
const folder = path.join(APP, "commerce_bridge", "doctype", "bridge_store_connection", "bridge_store_connection");
const fields = Object.fromEntries(JSON.parse(fs.readFileSync(folder + ".json", "utf8")).fields.map((field) => [field.fieldname, field]));
const label = (name) => fields[name].label;
const named = (name) => page.SET_UPS.find((one) => one.name === name);
const kinds = page.SET_UPS.flatMap((one) => one.kinds.map((kind) => [one, kind]));

test("three set-ups, each offered for a store of its kind and none before a store is chosen", () => {
	assert.deepEqual(page.offered({ store_kind: "woocommerce" }).map((one) => one.name), ["WooCommerce shop", "Practice shop"]);
	assert.deepEqual(page.offered({ store_kind: "medusa" }).map((one) => one.name), ["Medusa shop", "Practice shop"]);
	assert.deepEqual(page.offered({}), []);
});

test("a set-up only ticks boxes, and never one that opens the store or holds a key", () => {
	for (const [one, kind] of kinds) {
		for (const [name, value] of Object.entries(one.values[kind])) {
			assert.equal(fields[name].fieldtype, "Check", name);
			assert.equal(value, 1, name);
			assert.ok(!page.NEVER.includes(name), name);
		}
	}
	for (const [name, field] of Object.entries(fields)) {
		if (field.fieldtype === "Password" || name === "sending_allowed" || name === "key_access") assert.ok(page.NEVER.includes(name), name);
	}
	// Even a list that asked for it would not get it.
	const wrong = { values: { woocommerce: { sending_allowed: 1, send_stock: 1 } } };
	assert.deepEqual(page.changes({ store_kind: "woocommerce" }, wrong).map((row) => row.field), ["send_stock"]);
});

test("what needs somebody else first is left out, with the reason", () => {
	for (const [one, kind] of kinds) {
		for (const row of page.left_out({ store_kind: kind }, one)) {
			assert.ok(fields[row.field], row.field);
			assert.ok(row.why, row.field);
			assert.ok(!(row.field in one.values[kind]), row.field);
		}
	}
	for (const name of ["send_packs", "several_sellers", "send_categories", "send_sale_prices", "send_page_details"]) {
		assert.ok(!(name in named("Medusa shop").values.medusa), name);
	}
	assert.ok(!("read_orders_hourly" in named("Practice shop").values.woocommerce));
	assert.equal(page.left_out({ store_kind: "medusa", send_packs: 1 }, named("Medusa shop")).find((row) => row.field === "send_packs").on, true);
});

test("only the boxes that would change are listed, with the value now and the new one", () => {
	const doc = { store_kind: "woocommerce", send_stock: 1, send_prices: "0", send_group_prices: 1 };
	const before = JSON.stringify(doc);
	const rows = page.changes(doc, named("Practice shop"));
	assert.deepEqual(rows, [
		{ field: "send_prices", now: 0, becomes: 1 },
		{ field: "take_off_stopped", now: 0, becomes: 1 },
		{ field: "compare_daily", now: 0, becomes: 1 },
	]);
	const html = page.preview_html(doc, named("Practice shop"), label);
	assert.match(html, /<td>Send Prices to This Store<\/td><td>Off<\/td><td>On<\/td>/);
	assert.doesNotMatch(html, /<td>Send Stock Figures/);
	assert.equal(JSON.stringify(doc), before, "looking changes nothing");
	const all = Object.assign({ store_kind: "woocommerce" }, named("Practice shop").values.woocommerce);
	assert.deepEqual(page.changes(all, named("Practice shop")), []);
	assert.match(page.preview_html(all, named("Practice shop"), label), /There is nothing to change/);
});

test("the window names what the save will ask for", () => {
	const woo = { store_kind: "woocommerce" };
	assert.deepEqual(page.missing(woo, page.changes(woo, named("WooCommerce shop"))).sort(), [
		"drafts_from", "order_company", "order_warehouse", "payment_accounts", "stock_warehouses", "store_price_list",
	]);
	const market = { store_kind: "woocommerce", market: "Ghana", drafts_from: "2026-12-25", payment_accounts: [{}] };
	assert.deepEqual(page.missing(market, page.changes(market, named("WooCommerce shop"))), []);
	const medusa = { store_kind: "medusa", medusa_surfaces: [] };
	assert.deepEqual(page.missing(medusa, page.changes(medusa, named("Practice shop"))), ["medusa_surfaces", "store_price_list"]);
	for (const name of Object.keys(page.NEEDS)) assert.ok(fields[name], name);
});

test("every switch of the form has its words in What Is On", () => {
	for (const [name, field] of Object.entries(fields)) {
		if (field.fieldtype === "Check" && !field.read_only) assert.ok(page.SWITCHES[name], name);
	}
	for (const name of Object.keys(page.SWITCHES)) assert.equal(fields[name].fieldtype, "Check", name);
});

test("What Is On says whether anything goes to the store, and why not", () => {
	const doc = { store_kind: "medusa", send_products: 1, send_stock: 1, send_prices: 1, compare_daily: 1 };
	let said = page.summary(doc);
	assert.match(said.held, /Sending to This Store Is Allowed is not ticked/);
	// Send Prices is WooCommerce's: ticked at a Medusa store it does nothing, and is not said to.
	assert.deepEqual(said.goes, ["Approved products, with their prices, every hour.", "How many of each product can be sold, soon after it changes."]);
	assert.equal(said.other.length, 1);
	assert.match(page.summary_html(doc), /Nothing goes to this store now\..*Ready to go to the store once sending is open:/s);

	assert.match(page.summary(Object.assign({ __onload: { sending_held: "Store Not Live" } }, doc)).held, /not ticked.*not set to Live/);

	const open = Object.assign({}, doc, { sending_allowed: 1, key_access: "Read and Write", __onload: { sending_held: "Store Not Live" } });
	assert.match(page.summary(open).held, /not set to Live/);
	open.__onload.sending_held = null;
	assert.equal(page.summary(open).held, "");
	assert.match(page.summary_html(open), /Sending to this store is open\..*Goes to the store:/s);
	assert.match(page.preview_html(open, named("Medusa shop"), label), /starts to go there soon after you save/);
	assert.match(page.summary_html({ store_kind: "woocommerce" }), /No box is switched on yet/);
	assert.match(page.summary_html({}), /Choose the store below/);
});

test("a faster reading is said once", () => {
	const said = page.summary({ store_kind: "woocommerce", read_orders_hourly: 1, read_orders_every_five_minutes: 1 });
	assert.deepEqual(said.other, ["New orders are read every five minutes, and become draft Sales Orders."]);
});

function form(doc, write, roles) {
	const made = { buttons: [], set: [], saved: 0, shown: "", alerts: [] };
	global.frappe.user = { has_role: (role) => roles.includes(role) };
	global.frappe.show_alert = (alert) => made.alerts.push(alert.message);
	made.frm = {
		doc: doc,
		doctype: "Bridge Store Connection",
		perm: [{ write: write }],
		fields_dict: { what_is_on: { $wrapper: { html: (html) => (made.shown = html) } } },
		add_custom_button: (words) => made.buttons.push(words),
		set_value: (values) => { made.set.push(values); Object.assign(doc, values); },
		save: () => (made.saved += 1),
	};
	return made;
}

test("only a System Manager is offered a set-up; opening the page changes nothing", () => {
	const manager = form({ store_kind: "medusa" }, 1, ["System Manager"]);
	page.mount(manager.frm);
	assert.deepEqual(manager.buttons, ["Use a ready-made set-up"]);
	assert.deepEqual(manager.set, []);
	assert.match(manager.shown, /Nothing goes to this store now/);
	const reader = form({ store_kind: "medusa" }, 0, ["PIM Manager"]);
	page.mount(reader.frm);
	assert.deepEqual(reader.buttons, []);
	assert.match(reader.shown, /Nothing goes to this store now/);
});

test("each company's SKU: whose they are at a WooCommerce shop, and beside the sellers at a Medusa store", () => {
	const goes = (doc) => page.summary({ sending_allowed: 1, send_company_skus: 1, ...doc }).goes.join(" ");
	const shop = (without) => goes({ store_kind: "woocommerce", __onload: { company_skus: { company: "A Ltd", without: without } } });
	assert.match(shop(0), /the SKU of A Ltd, the company that sells in this shop\.$/);
	assert.match(shop(1), /1 of them has none yet and keeps the PIM's code/);
	assert.match(shop(12), /12 of them have none yet and keep the PIM's code/);
	assert.match(goes({ store_kind: "woocommerce" }), /the company that sells in this shop/, "ticked and not saved yet");
	assert.doesNotMatch(goes({ store_kind: "medusa" }), /SKU/, "only with several sellers");
	assert.match(goes({ store_kind: "medusa", several_sellers: 1 }), /beside each seller/);
	const why = (kind) => page.left_out({ store_kind: kind }, named(kind === "medusa" ? "Medusa shop" : "WooCommerce shop")).find((row) => row.field === "send_company_skus").why;
	assert.match(why("woocommerce"), /gets another SKU with its next sending/);
	assert.match(why("medusa"), /reads each company's SKU/);
});

test("a press puts the boxes on the form and saves nothing", async () => {
	const made = form({ store_kind: "medusa", send_stock: 1 }, 1, ["System Manager"]);
	await page.apply(made.frm, named("Practice shop"));
	assert.deepEqual(made.set, [{ send_products: 1, send_tax_lines: 1, compare_daily: 1 }]);
	assert.equal(made.saved, 0);
	assert.match(made.alerts[0], /Nothing is saved yet/);
	assert.match(made.shown, /Approved products/);
});
