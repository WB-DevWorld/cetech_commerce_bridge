const test = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");

global.frappe = { ui: { form: { on() {} } } };

const APP = path.resolve(__dirname, "..", "..");
const FOLDER = path.join(APP, "commerce_bridge", "doctype", "bridge_delivery_set_up");
const page = require(path.join(FOLDER, "bridge_delivery_set_up.js"));
const section = require(path.join(APP, "public", "js", "store_connection_delivery.js"));
const meta = JSON.parse(fs.readFileSync(path.join(FOLDER, "bridge_delivery_set_up.json"), "utf8"));
const MEDUSA = "The shop's own delivery choices (Medusa)";
const ENGINE = "The Delivery Engine at the shop";

function saved(values) {
	return Object.assign({ name: "abc", choices: [{ title: "Standard Delivery" }] }, values);
}

test("the page says whether the set-up counts, and why not", () => {
	const fresh = page.describe({ __islocal: 1 }, true);
	assert.match(fresh.text, /counts once a person has checked it/);
	assert.deepEqual(fresh.buttons, []);
	const waiting = page.describe(saved({ __onload: { counts: false, why_not: "Nobody has checked it yet." } }), true);
	assert.equal(waiting.colour, "orange");
	assert.match(waiting.text, /does not count yet\. Nobody has checked it yet\./);
	const counting = page.describe(saved({ confirmed_by: "a", confirmed_on: "b", __onload: { counts: true } }), true);
	assert.equal(counting.colour, "green");
	assert.match(counting.text, /This set-up counts/);
});

test("every set-up says that nothing here prices a delivery", () => {
	for (const managed_by of [MEDUSA, ENGINE, "By hand"]) {
		assert.match(page.describe(saved({ managed_by: managed_by, __onload: {} }), true).text, /Nothing here prices a delivery/, managed_by);
	}
});

test("for the Delivery Engine the page says the choices are typed by hand", () => {
	const view = page.describe(saved({ managed_by: ENGINE, __onload: { store_kind: "woocommerce" } }), true);
	assert.match(view.text, /no address to read its choices from yet, so type them by hand/);
	assert.ok(!view.buttons.includes("read"));
});

test("reading from the shop is offered for a Medusa store only, and never on unsaved changes", () => {
	const medusa = saved({ managed_by: MEDUSA, __onload: { store_kind: "medusa" } });
	assert.deepEqual(page.describe(medusa, true).buttons, ["read", "check"]);
	assert.deepEqual(page.describe(Object.assign({ __unsaved: 1 }, medusa), true).buttons, []);
	assert.deepEqual(page.describe(medusa, false).buttons, []);
	assert.deepEqual(page.describe(saved({ __onload: { store_kind: "woocommerce" } }), true).buttons, ["check"]);
});

test("the check is offered only while there is a choice to check and nobody has checked it", () => {
	assert.deepEqual(page.describe(saved({ choices: [], __onload: {} }), true).buttons, []);
	assert.deepEqual(page.describe(saved({ confirmed_by: "a", confirmed_on: "b", __onload: { counts: true } }), true).buttons, []);
});

test("the buttons carry the words of the record type's own description", () => {
	assert.equal(page.CHECKED, "I have checked this set-up");
	assert.match(meta.fields.find((field) => field.fieldname === "confirmed_by").description, new RegExp(page.CHECKED));
	assert.equal(page.READ_BUTTON, "Read the delivery choices from the shop");
});

test("only managers are offered the buttons", () => {
	const as = (roles, user) => ({ session: { user: user || "a@example.test" }, user: { has_role: (role) => roles.includes(role) } });
	assert.equal(page.may_manage(as(["PIM Manager"])), true);
	assert.equal(page.may_manage(as(["System Manager"])), true);
	assert.equal(page.may_manage(as(["PIM Editor", "PIM Reviewer"])), false);
	assert.equal(section.may_add(as(["PIM Editor"])), false);
	assert.equal(section.may_add(as([], "Administrator")), true);
});

test("the Store Connection lists the shop's set-ups and says how many products wait", () => {
	const doc = {
		__onload: {
			delivery: {
				hold: true,
				set_up: false,
				countries: ["Ghana"],
				waiting: 2,
				rows: [
					{ name: "one", country: "Ghana", place: "", choices: 2, pick_up: true, counts: false, why_not: "Nobody has checked it yet." },
					{ name: "two", country: "Togo", place: "Lomé <b>", choices: 1, pick_up: false, counts: true, why_not: null },
				],
			},
		},
	};
	const html = section.html(doc);
	assert.match(html, /2 products wait for a delivery set-up at this shop\./);
	assert.match(html, /<a href="\/app\/bridge-delivery-set-up\/one">Ghana<\/a>: 2 choices, with pick-up\. It does not count yet\. Nobody has checked it yet\./);
	assert.match(html, /Togo, Lomé &lt;b&gt;<\/a>: 1 choice\. Checked: it counts\./);
	assert.match(html, /New products are held until a set-up for Ghana has been checked\./);
	assert.match(html, /The delivery system keeps the areas, the prices and the rules\./);
	doc.__onload.delivery.waiting = 1;
	assert.match(section.html(doc), /1 product waits for a delivery set-up at this shop\./);
});

test("a shop with nothing set up, and a connection not saved yet, say so", () => {
	assert.match(section.html({ __onload: { delivery: { hold: false, set_up: false, countries: [], waiting: 0, rows: [] } } }), /This shop has no delivery set-up yet\./);
	assert.doesNotMatch(section.html({ __onload: { delivery: { hold: false, set_up: false, countries: [], waiting: 0, rows: [] } } }), /New products are held/);
	assert.match(section.html({ __onload: { delivery: { hold: true, set_up: false, countries: [], waiting: 0, rows: [] } } }), /until a set-up for any country has been checked/);
	assert.match(section.html({}), /Save the connection first/);
});

test("the button adds a set-up for this shop, with its market's country filled in", () => {
	const made = [];
	const buttons = {};
	const frappe = { session: { user: "a@example.test" }, user: { has_role: (role) => role === "PIM Manager" }, new_doc: (doctype, values) => made.push([doctype, values]) };
	const frm = {
		doc: { external_instance: "shop_one", __onload: { delivery: { hold: false, set_up: false, countries: ["Ghana"], waiting: 0, rows: [] } } },
		fields_dict: { delivery_setups: { $wrapper: { html() {} } } },
		add_custom_button: (words, press) => (buttons[words] = press),
	};
	section.mount(frm, frappe);
	buttons[section.BUTTON]();
	assert.deepEqual(made, [["Bridge Delivery Set-up", { external_instance: "shop_one", country: "Ghana" }]]);
	const reader = { doc: frm.doc, fields_dict: frm.fields_dict, add_custom_button: () => assert.fail("no button for a reader") };
	section.mount(reader, { session: { user: "b@example.test" }, user: { has_role: () => false } });
});
