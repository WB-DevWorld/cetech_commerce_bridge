// What the checker found on screen on 30 Nov 2026 in the take-in's lists and pages (lane 3):
// the line at the top of an exception, a map line and a batch, their labels, and their lists.
const test = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");

global.frappe = { ui: { form: { on() {} } } };

const DOCTYPES = path.resolve(__dirname, "..", "..", "commerce_bridge", "doctype");
const exception = require(path.join(DOCTYPES, "bridge_intake_exception", "bridge_intake_exception.js"));
const mapLine = require(path.join(DOCTYPES, "bridge_map_line", "bridge_map_line.js"));
const batch = require(path.join(DOCTYPES, "bridge_intake_batch", "bridge_intake_batch.js"));
const meta = (name) => JSON.parse(fs.readFileSync(path.join(DOCTYPES, name, `${name}.json`), "utf8"));
const field = (data, name) => data.fields.find((row) => row.fieldname === name);

test("a product changed at the store is not said to have been kept as the store wrote it", () => {
	const changed = exception.describe({ state: "Open", held_back: 0, what_kind: "Changed at the Store" });
	assert.match(changed.text, /changed this product after it was taken in\. Nothing in the PIM was changed\./);
	assert.doesNotMatch(changed.text, /kept as the store wrote it/);
	const kept = exception.describe({ state: "Open", held_back: 0, what_kind: "Brand Not Mapped" });
	assert.match(kept.text, /kept as the store wrote it/);
	assert.equal(exception.describe({ state: "Open", held_back: "1", what_kind: "Category Not Mapped" }).colour, "orange");
	assert.equal(exception.describe({ state: "Dealt With", held_back: 1 }).colour, "green");
});

test("an exception is read by its product's name, and its store number stays on it", () => {
	const data = meta("bridge_intake_exception");
	assert.equal(data.title_field, "product_name");
	assert.equal(data.show_title_field_in_link, 1);
	assert.equal(field(data, "product_name").read_only, 1);
	assert.equal(field(data, "store_product").in_list_view, 1);
	assert.ok(field(data, "what_kind").options.split("\n").includes("No Category at the Store"));
});

test("a list shows its status once, not under two names", () => {
	assert.equal(field(meta("bridge_intake_exception"), "state").in_list_view, undefined);
	assert.equal(field(meta("bridge_map_line"), "state").in_list_view, undefined);
});

test("a category line with a PIM category but no family says what that means, and finds its products", () => {
	const line = { name: "store-c-44", kind: "Category", state: "Mapped", pim_category: "Drills", pim_family: null };
	const said = mapLine.describe(line);
	assert.match(said, /has a PIM category but no PIM family/);
	assert.match(said, /Choose the PIM family here and save/);
	assert.equal(mapLine.describe({ ...line, pim_family: "Drills" }), null);
	assert.equal(mapLine.describe({ ...line, kind: "Brand" }), null);
	assert.match(mapLine.describe({ ...line, state: "Suggested" }), /This is a suggestion/);
	assert.deepEqual(mapLine.held_back_filters(line), { map_line: "store-c-44", held_back: 1, state: "Open" });
});

test("a batch of Take in as imported names who took it in, not who approved it", () => {
	assert.deepEqual(batch.labels({ action: "Take In As Imported" }), { approved_by: "Taken In By", approved_on: "Taken In On" });
	assert.deepEqual(batch.labels({ action: "Confirm Matches" }), { approved_by: "Approved By", approved_on: "Approved On" });
	assert.equal(field(meta("bridge_intake_batch"), "approved_on").in_list_view, undefined);
});

test("an undone batch says who undid it, when, and what was removed and kept", () => {
	const note = "50 products removed, with their text, pictures and items; 65 ERPNext Items the PIM had made removed; 34 ERPNext Items that were there before kept.";
	const view = batch.describe({ status: "Undone", undo_note: note }, "Lane Manager", "30-11-2026 17:00");
	assert.equal(view.text, `This batch was undone by Lane Manager on 30-11-2026 17:00: ${note}`);
	assert.equal(view.undo, false);
	assert.equal(batch.describe({ status: "Undone" }, "Lane Manager", "30-11-2026").text, "This batch was undone by Lane Manager on 30-11-2026.");
	const working = batch.describe({ status: "Done", undo_note: "Being undone in the background" }, "", "");
	assert.equal(working.colour, "orange");
	assert.match(batch.describe({ status: "Done", action: "Take In As Imported" }, "", "").text, /Made by This Batch, on each product's line, says what was made/);
});

test("a batch line says in words what it made; the written list for the undo is hidden", () => {
	const row = meta("bridge_intake_batch_item");
	assert.equal(field(row, "made_in_words").label, "Made by This Batch");
	assert.equal(field(row, "created").hidden, 1);
	assert.doesNotMatch(field(row, "made_in_words").description, /For Take In As New/);
});

test("a take-in run's tick and its count of pictures have names of their own, and the count of exceptions a line", () => {
	const run = meta("bridge_take_in_run");
	assert.equal(field(run, "with_pictures").label, "Take the Pictures In Too");
	assert.equal(field(run, "pictures_taken").label, "Pictures Taken In");
	assert.match(field(run, "exceptions_listed").description, /^Everything this run listed in Intake Exceptions: the products held back/);
});

test("a store category whose PIM category's products go elsewhere may be chosen by a manager, and the list says so", () => {
	const mapped = { kind: "Category", state: "Mapped", pim_family: "f", pim_category: "building_materials" };
	assert.equal(mapLine.may_send_here({ ...mapped, sent_here: 0 }, true), true);
	assert.equal(mapLine.may_send_here({ ...mapped, sent_here: 1 }, true), false);
	assert.equal(mapLine.may_send_here({ ...mapped, sent_here: 0 }, false), false);
	assert.equal(mapLine.may_send_here({ ...mapped, pim_category: null, sent_here: 0 }, true), false);
	assert.equal(mapLine.may_send_here({ ...mapped, kind: "Brand", sent_here: 0 }, true), false);
	assert.equal(mapLine.may_send_here({ ...mapped, state: "Leave Out", sent_here: 0 }, true), false);
	assert.equal(
		mapLine.SEND_HERE,
		"cetech_commerce_bridge.commerce_bridge.doctype.bridge_map_line.bridge_map_line.send_products_here"
	);
	const data = meta("bridge_map_line");
	for (const name of ["sent_here", "sending_note", "sending_chosen_by"]) {
		assert.equal(field(data, name).read_only, 1, name);
	}
	const settings = {};
	global.frappe.listview_settings = settings;
	global.__ = (text) => text;
	require(path.join(DOCTYPES, "bridge_map_line", "bridge_map_line_list.js"));
	const list = settings["Bridge Map Line"];
	assert.deepEqual(list.get_indicator({ ...mapped, sent_here: 0 }).slice(0, 2), ["Mapped, Not Sent Here", "blue"]);
	assert.deepEqual(list.get_indicator({ ...mapped, sent_here: 1 }).slice(0, 2), ["Mapped", "green"]);
	assert.deepEqual(list.get_indicator({ ...mapped, pim_family: null, sent_here: 0 }).slice(0, 2), ["Mapped, No Family", "orange"]);
	delete global.__;
});

test("after Send products here the line is read again, and the line products are sent to offers no button", () => {
	// Review of 0.13.3, finding 3: the saved line is drawn from what the server sends back.
	const saved = global.frappe;
	const calls = [];
	const buttons = {};
	const intros = [];
	global.frappe = {
		...saved,
		session: { user: "manager@example.com" },
		user: { has_role: (role) => role === "PIM Manager" },
		confirm: (_question, yes) => yes(),
		call: (options) => {
			calls.push(options.method);
			options.callback({ message: "sent" });
		},
		show_alert: () => {},
		set_route: () => {},
	};
	const form = (doc) => ({
		doc,
		is_new: () => false,
		is_dirty: () => false,
		set_intro: (text) => intros.push(text),
		add_custom_button: (label, action) => {
			buttons[label] = action;
		},
		reload_doc: () => calls.push("reload"),
	});
	const mapped = {
		name: "store-c-552",
		kind: "Category",
		state: "Mapped",
		pim_family: "f",
		pim_category: "building_materials",
	};
	try {
		mapLine.mount(form({ ...mapped, sent_here: 0, sending_note: "Products are sent to 715, not to this one." }));
		assert.deepEqual(intros, ["Products are sent to 715, not to this one."]);
		buttons["Send products here"]();
		assert.deepEqual(calls, [mapLine.SEND_HERE, "reload"]);
		for (const label of Object.keys(buttons)) {
			delete buttons[label];
		}
		intros.length = 0;
		mapLine.mount(form({ ...mapped, sent_here: 1, sending_note: "Products are sent to this store category." }));
		assert.deepEqual(Object.keys(buttons), ["Products held back for this line"]);
		assert.deepEqual(intros, []);
	} finally {
		global.frappe = saved;
	}
});
