const test = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");

global.frappe = { ui: { form: { on() {} } } };

const APP = path.resolve(__dirname, "..", "..");
const FOLDER = path.join(APP, "commerce_bridge", "doctype", "bridge_product_delivery");
const page = require(path.join(FOLDER, "bridge_product_delivery.js"));
const meta = JSON.parse(fs.readFileSync(path.join(FOLDER, "bridge_product_delivery.json"), "utf8"));
const SHOPS = [
	{ value: "sc_MATLAO", label: "Matlao app (sc_MATLAO)" },
	{ value: "sc_WEB", label: "CETECH web store (sc_WEB)" },
];

function form(doc) {
	const frm = { doc: doc, shown: null, data: null, fields_dict: {} };
	frm.toggle_display = (field, shown) => {
		frm.shown = [field, shown];
	};
	frm.fields_dict[page.FIELD] = {
		set_data(data) {
			frm.data = data;
		},
	};
	return frm;
}

test("a store that is one shop is not asked for a sales channel", () => {
	assert.deepEqual(page.describe({ external_instance: "shop" }, []), { shown: false, options: [] });
	assert.deepEqual(page.describe({}, undefined), { shown: false, options: [] });
});

test("a Medusa store's shops are offered by the name their orders get", () => {
	const view = page.describe({ external_instance: "medusa" }, SHOPS);
	assert.equal(view.shown, true);
	assert.deepEqual(view.options, SHOPS);
});

test("a wish keeps showing its channel when the connection no longer lists it", () => {
	const view = page.describe({ medusa_sales_channel: "sc_GONE" }, SHOPS);
	assert.deepEqual(view.options.map((row) => row.value), ["sc_MATLAO", "sc_WEB", "sc_GONE"]);
	assert.equal(page.describe({ medusa_sales_channel: "sc_GONE" }, []).shown, true);
});

test("the page asks for the shops of the chosen store, and drops an answer for another store", () => {
	const calls = [];
	const frappe = { call: (request) => calls.push(request) };
	const frm = form({ external_instance: "medusa" });
	page.mount(frm, frappe);
	assert.equal(calls[0].method, "cetech_commerce_bridge.delivery_setup.channels_for_a_wish");
	assert.deepEqual(calls[0].args, { store: "medusa" });
	frm.doc.external_instance = "another";
	calls[0].callback({ message: SHOPS });
	assert.equal(frm.data, null);
	frm.doc.external_instance = "medusa";
	calls[0].callback({ message: SHOPS });
	assert.deepEqual(frm.shown, ["medusa_sales_channel", true]);
	assert.deepEqual(frm.data, SHOPS);
	const empty = form({});
	page.mount(empty, frappe);
	assert.equal(calls.length, 1);
	assert.deepEqual(empty.shown, ["medusa_sales_channel", false]);
});

test("the box is optional, set once, and says what an empty one means", () => {
	const field = meta.fields.find((row) => row.fieldname === page.FIELD);
	assert.equal(field.label, "For This Sales Channel Only");
	assert.ok(!field.reqd);
	assert.equal(field.set_only_once, 1);
	assert.match(field.description, /Left empty, the wish is for every shop of the store/);
});
