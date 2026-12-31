const test = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");

global.frappe = { ui: { form: { on() {} } } };

const DOCTYPE_DIR = path.resolve(__dirname, "..", "..", "commerce_bridge", "doctype", "bridge_market");
const page = require(path.join(DOCTYPE_DIR, "bridge_market.js"));
const meta = JSON.parse(fs.readFileSync(path.join(DOCTYPE_DIR, "bridge_market.json"), "utf8"));

test("warehouses, accounts and the tax template are offered only from the market's company", () => {
	const doc = { order_company: "CETECH Ghana", currency: "GHS" };
	for (const name of ["order_warehouse", "stock_warehouses", "delivery_account", "fee_account", "tax_account", "sales_tax_template"]) {
		assert.equal(page.filters(name, doc).company, "CETECH Ghana", name);
	}
	assert.equal(page.filters("order_warehouse", {}).company, "");
	assert.equal(page.filters("order_warehouse", doc).is_group, 0);
	assert.equal(page.filters("sales_tax_template", doc).disabled, 0);
});

test("price lists are offered only for selling, in the market's currency", () => {
	for (const name of ["store_price_list", "sale_price_list"]) {
		assert.deepEqual(page.filters(name, { currency: "GHS" }), { selling: 1, enabled: 1, currency: "GHS" });
		assert.deepEqual(page.filters(name, {}), { selling: 1, enabled: 1 });
	}
	assert.equal(page.filters("country", {}), null);
});

test("a charge on its own is booked under an Item that is sold and not kept in stock", () => {
	assert.deepEqual(page.filters("fee_item", { order_company: "CETECH Ghana" }), {
		is_stock_item: 0,
		is_sales_item: 1,
		disabled: 0,
		has_variants: 0,
	});
});

// A form built as Frappe 16 builds it: `set_query(field, parent, query)` reaches the parent's grid,
// which only a Table box has; a Table MultiSelect box has none (frappe/form/form.js, set_query).
function frappeForm(fields) {
	const fields_dict = {};
	for (const field of fields) {
		const control = { df: field };
		if (field.fieldtype === "Table") {
			const columns = {};
			control.grid = { get_field: (name) => (columns[name] = columns[name] || {}) };
		}
		fields_dict[field.fieldname] = control;
	}
	return {
		fields_dict,
		set_query(fieldname, opt1, opt2) {
			if (opt2) {
				this.fields_dict[opt1].grid.get_field(fieldname).get_query = opt2;
			} else if (this.fields_dict[fieldname]) {
				this.fields_dict[fieldname].get_query = opt1;
			}
		},
	};
}

test("the form draws: setting its filters does not stop on the Table MultiSelect box", () => {
	const frm = frappeForm(meta.fields);
	assert.doesNotThrow(() => page.mount(frm));
	// The warehouses box is a Table MultiSelect: its own query filters the warehouses it offers.
	assert.equal(meta.fields.find((field) => field.fieldname === "stock_warehouses").fieldtype, "Table MultiSelect");
	const query = frm.fields_dict.stock_warehouses.get_query({ order_company: "CETECH Ghana" });
	assert.deepEqual(query, { filters: { company: "CETECH Ghana", is_group: 0 } });
});

test("every box with a filter is on the form, and each is set on the form", () => {
	const names = meta.fields.map((field) => field.fieldname);
	const set = [];
	page.mount({ set_query: (...args) => set.push(args.length === 3 ? `${args[1]}.${args[0]}` : args[0]) });
	for (const name of set) {
		assert.ok(names.includes(name.split(".")[0]), name);
	}
	assert.deepEqual(set.sort(), [
		"delivery_account",
		"fee_account",
		"fee_item",
		"order_warehouse",
		"sale_price_list",
		"sales_tax_template",
		"stock_warehouses",
		"store_price_list",
		"tax_account",
	]);
});

test("the language is English or French", () => {
	const language = meta.fields.find((field) => field.fieldname === "language");
	assert.deepEqual(language.options.split("\n"), ["en", "fr"]);
	assert.equal(language.default, "en");
	// Kept as Frappe's codes; shown by name (the re-run of 4 Dec 2026, M.23).
	assert.ok(!/\ben\b|\bfr\b/.test(language.description), language.description);
	assert.deepEqual(
		page.LANGUAGES.map((row) => row.value),
		["en", "fr"]
	);
	assert.equal(page.languageName("en"), "English");
	assert.equal(page.languageName("fr"), "French");
	const set = {};
	const field = {};
	page.mount_languages(
		{ set_df_property: (name, what, value) => (set[name + "." + what] = value) },
		{ meta: { docfield_map: { "Bridge Market": { language: field } } } }
	);
	assert.deepEqual(set["language.options"], [
		{ value: "en", label: "English" },
		{ value: "fr", label: "French" },
	]);
	assert.equal(field.formatter("fr"), "French");
});

test("a reader who may not change a market is told who changes it; a System Manager is not", () => {
	const said = [];
	const form = (write) => ({
		is_new: () => false,
		perm: [{ read: 1, write: write }],
		set_intro: (text, colour) => said.push([text, colour]),
	});
	page.say_who_changes_it(form(0));
	page.say_who_changes_it(form(1));
	assert.deepEqual(said, [["Only a System Manager changes a market. If something here should change, ask one.", "blue"]]);
});

test("after the company changes, the company's boxes forget what they offered before (M.3)", () => {
	const warehouse = { $input: { cache: { Warehouse: { "": ["Old - SHC"] } } } };
	page.forget_offers({ fields_dict: { order_warehouse: warehouse } });
	assert.deepEqual(warehouse.$input.cache, {});
});
