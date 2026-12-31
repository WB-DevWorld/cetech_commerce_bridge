const test = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");

const registered = {};
global.frappe = {
	ui: {
		form: {
			on(doctype, events) {
				registered[doctype] = events;
			},
		},
	},
	session: { user: "manager@example.com" },
	user: {
		roles: ["PIM Manager"],
		has_role(role) {
			return this.roles.includes(role);
		},
	},
	call() {
		throw new Error("call before a test spy");
	},
	prompt() {
		throw new Error("prompt before a test spy");
	},
};

const DOCTYPE_DIR = path.resolve(__dirname, "..", "..", "commerce_bridge", "doctype", "bridge_outgoing_change");
const page = require(path.join(DOCTYPE_DIR, "bridge_outgoing_change.js"));
const meta = JSON.parse(fs.readFileSync(path.join(DOCTYPE_DIR, "bridge_outgoing_change.json"), "utf8"));

function options(fieldname) {
	return meta.fields
		.find((field) => field.fieldname === fieldname)
		.options.split("\n")
		.filter(Boolean);
}

function form(doc) {
	const seen = { intro: null, buttons: {}, reloaded: 0 };
	return {
		doc: doc,
		seen: seen,
		is_new: () => false,
		set_intro(text, colour) {
			seen.intro = { text, colour };
		},
		add_custom_button(label, handler) {
			seen.buttons[label] = handler;
		},
		reload_doc() {
			seen.reloaded += 1;
		},
	};
}

test("the page registers itself for the record type", () => {
	assert.equal(typeof registered["Bridge Outgoing Change"].refresh, "function");
});

test("every status of the record type has a line and a colour", () => {
	for (const status of options("status")) {
		const view = page.describe({ status }, true);
		assert.ok(view.text.length > 20, status);
		assert.notEqual(view.colour, undefined, status);
		assert.ok(page.COLOUR[status], status);
	}
});

function heldReasons() {
	// The reasons are the ones the send list writes: the HELD_ lines of sending/__init__.py.
	const source = fs.readFileSync(path.resolve(__dirname, "..", "..", "sending", "__init__.py"), "utf8");
	return [...source.matchAll(/^HELD_\w+ = "(.+)"$/gm)].map((match) => match[1]);
}

test("every reason for holding a change has a line that says what ends it", () => {
	const reasons = heldReasons();
	// Seven of the send list itself, and two of the delivery set-up (delivery_setup.py).
	assert.equal(reasons.length, 9);
	assert.deepEqual(Object.keys(page.HELD).sort(), reasons.slice().sort());
	for (const reason of reasons) {
		const view = page.describe({ status: "Waiting", held_for: reason }, true);
		assert.equal(view.text, page.HELD[reason], reason);
		assert.match(view.text, /waits|goes out after/, reason);
	}
});

test("a reason for holding is shown only while the change waits", () => {
	const view = page.describe({ status: "Sent", held_for: "No Sender Installed" }, true);
	assert.equal(view.text, page.TEXT.Sent);
});

test("a change closed without a word to the store never says that it reached the store", () => {
	const view = page.describe({ status: "Sent", nothing_told: "Order 12 is a delivery. Nothing to tell." }, true);
	assert.match(view.text, /^Nothing was sent to the store/);
	assert.match(view.text, /Nothing Was Sent, below, says why/);
	assert.equal(view.colour, "gray");
	assert.deepEqual(view.buttons, []);
});

test("a stock figure kept back says to count, and leaves both ways open", () => {
	const doc = { status: "Needs Attention", last_error_code: "fewer_at_store" };
	const view = page.describe(doc, true);
	assert.match(view.text, /count the goods/);
	assert.match(view.text, /the right figure goes by itself/);
	assert.deepEqual(view.buttons, ["try_again", "cancel"]);
	assert.doesNotMatch(page.describe({ status: "Needs Attention" }, true).text, /count the goods/);
});

test("each stage offers only the steps that apply to it", () => {
	const expected = {
		Waiting: ["cancel"],
		Sending: [],
		Sent: [],
		"Will Retry": ["try_again", "cancel"],
		"Needs Attention": ["try_again", "cancel"],
		"Not Confirmed": ["arrived", "not_arrived"],
		Replaced: [],
		Cancelled: [],
	};
	for (const status of options("status")) {
		assert.deepEqual(page.describe({ status }, true).buttons, expected[status], status);
	}
});

test("someone who may not decide is offered no step", () => {
	for (const status of options("status")) {
		assert.deepEqual(page.describe({ status }, false).buttons, [], status);
	}
});

test("the page shows the line and the buttons, and a button calls its method", () => {
	const frm = form({ name: "abc123", status: "Needs Attention" });
	page.mount(frm);
	assert.equal(frm.seen.intro.text, page.TEXT["Needs Attention"]);
	assert.equal(frm.seen.intro.colour, "red");
	assert.deepEqual(Object.keys(frm.seen.buttons), ["Try again now", "Cancel this change"]);

	const calls = [];
	global.frappe.call = (request) => {
		calls.push(request);
		request.callback();
	};
	frm.seen.buttons["Try again now"]();
	assert.equal(calls[0].method, page.METHODS.try_again);
	assert.deepEqual(calls[0].args, { name: "abc123" });
	assert.equal(frm.seen.reloaded, 1);
});

test("cancelling and settling ask for a note first", () => {
	const prompts = [];
	const calls = [];
	global.frappe.prompt = (fields, done, title, action) => {
		prompts.push({ fields, title, action });
		done({ note: "Seen at the store.", external_reference: "551" });
	};
	global.frappe.call = (request) => calls.push(request);

	const stopped = form({ name: "abc123", status: "Waiting" });
	page.mount(stopped);
	stopped.seen.buttons["Cancel this change"]();
	assert.equal(prompts[0].fields.find((field) => field.fieldname === "note").reqd, 1);
	assert.equal(calls[0].method, page.METHODS.cancel);
	assert.deepEqual(calls[0].args, { name: "abc123", note: "Seen at the store." });

	const unsure = form({ name: "abc123", status: "Not Confirmed" });
	page.mount(unsure);
	unsure.seen.buttons["It arrived"]();
	assert.deepEqual(calls[1].args, {
		name: "abc123",
		arrived: 1,
		note: "Seen at the store.",
		external_reference: "551",
	});
	unsure.seen.buttons["It did not arrive"]();
	assert.equal(calls[2].method, page.METHODS.confirm);
	assert.deepEqual(calls[2].args, { name: "abc123", arrived: 0, note: "Seen at the store." });
});

test("a sent change whose reference does not agree asks for a person", () => {
	const doc = { status: "Sent", id_problem: "The store answered with reference 9, but the PIM holds 7." };
	const view = page.describe(doc, true);
	assert.equal(view.text, page.REFERENCE_PROBLEM);
	assert.equal(view.colour, "orange");
	assert.deepEqual(view.buttons, ["settle_reference"]);
	assert.deepEqual(page.describe(doc, false).buttons, []);
	// A reference problem is only about a change that reached the store.
	assert.equal(page.describe({ status: "Waiting", id_problem: "x" }, true).text, page.TEXT.Waiting);

	const prompts = [];
	const calls = [];
	global.frappe.prompt = (fields, done) => {
		prompts.push(fields);
		done({ note: "The store's number is right; mapping corrected." });
	};
	global.frappe.call = (request) => calls.push(request);
	const frm = form(Object.assign({ name: "abc123" }, doc));
	page.mount(frm);
	assert.deepEqual(Object.keys(frm.seen.buttons), ["Reference checked"]);
	frm.seen.buttons["Reference checked"]();
	assert.equal(prompts[0][0].reqd, 1);
	assert.equal(calls[0].method, page.METHODS.settle_reference);
	assert.deepEqual(calls[0].args, { name: "abc123", note: "The store's number is right; mapping corrected." });
});

test("an update of a product has the way back to the product's page", () => {
	const routes = [];
	global.frappe.set_route = (...route) => routes.push(route);
	const frm = form({ name: "abc123", status: "Sent", subject_doctype: "PIM Product Model", subject_name: "PIM-PM-1" });
	page.mount(frm);
	assert.deepEqual(Object.keys(frm.seen.buttons), ["Back to the product"]);
	frm.seen.buttons["Back to the product"]();
	assert.deepEqual(routes, [["pim-home", "product", "PIM-PM-1"]]);
});

test("the list colours every status the record type has", () => {
	const source = fs.readFileSync(path.join(DOCTYPE_DIR, "bridge_outgoing_change_list.js"), "utf8");
	for (const status of options("status")) {
		assert.ok(source.includes(status), status);
	}
});

test("a change the store app took back itself is not said to be a PIM Manager's", () => {
	// The re-run of 4 Dec 2026 (D.29, W.18, W.19): "A PIM Manager cancelled this change" where no one had.
	const taken = page.describe({ status: "Cancelled", decision_note: "Taken back: the Delivery Note DN-1 was cancelled." }, true);
	assert.equal(taken.text, page.TAKEN_BACK);
	assert.match(taken.text, /^The store app took this change back before it went to the store/);
	assert.doesNotMatch(taken.text, /PIM Manager/);
	assert.deepEqual(taken.buttons, []);
	const person = page.describe({ status: "Cancelled", decided_by: "manager@example.com", decision_note: "Not wanted" }, true);
	assert.match(person.text, /cancelled this change, so it was not sent\. Decided By and the Note say who and why\./);
	const status = meta.fields.find((field) => field.fieldname === "status").description;
	assert.match(status, /Cancelled: stopped before it was sent, by a PIM Manager or a System Manager, or taken back by the store app itself/);
	const section = meta.fields.find((field) => field.fieldname === "decision_section");
	assert.equal(section.label, "Decision");
	// The Note of a take-back is not folded away.
	const rule = section.collapsible_depends_on.replace(/^eval:/, "");
	assert.equal(Boolean(new Function("doc", `return (${rule});`)({ decision_note: "Taken back: ..." })), true);
});

test("a person's cancel is said to be theirs, even when their note starts like a take-back", () => {
	// The upgrade rehearsal of 4 Dec 2026: a PIM Manager cancelled order 8102's change with this note.
	const person = page.describe(
		{
			status: "Cancelled",
			decided_by: "sheets.pim@sheets.test",
			decision_note: "Taken back by hand: the customer collected order 8102 on the phone's word.",
		},
		true,
	);
	assert.notEqual(person.text, page.TAKEN_BACK);
	assert.doesNotMatch(person.text, /The store app took this change back/);
	assert.match(person.text, /cancelled this change, so it was not sent\. Decided By and the Note say who and why\./);
});

test("Decided By shows the person's full name the server sends, not the login's email", () => {
	const refreshed = [];
	const frm = {
		doc: { decided_by: "sheets.system@sheets.test", __onload: { full_names: { decided_by: "Sheets System" } } },
		refresh_field: (name) => refreshed.push(name),
	};
	page.showFullNames(frm);
	assert.equal(frm.doc.decided_by_full_name, "Sheets System");
	assert.deepEqual(refreshed, ["decided_by"]);
	const empty = { doc: { decided_by: "" }, refresh_field: () => assert.fail("nothing to refresh") };
	page.showFullNames(empty);
});

test("Kind of Change shows words, not the sending code; an unknown code shows as it is", () => {
	const sender = fs.readFileSync(path.resolve(__dirname, "..", "..", "woocommerce", "sender.py"), "utf8");
	const codes = [...sender.matchAll(/^[A-Z_]+ = "([a-z]+\.[a-z_]+\.[a-z]+)"/gm)].map((found) => found[1]);
	assert.ok(codes.length >= 8, codes.join(", "));
	for (const code of codes) {
		assert.ok(page.KIND[code], `no words for ${code}`);
	}
	assert.equal(page.kindWords("order.status.save"), "Order status");
	assert.equal(page.kindWords("something.new.save"), "something.new.save");
	const field = {};
	page.mountKinds({ meta: { docfield_map: { "Bridge Outgoing Change": { operation: field } } } });
	assert.equal(field.formatter("price.group.save"), "Group price");
});

test("the key of what a change is about sits under Technical, and Kind of Change's help names no code", () => {
	const names = meta.fields.map((row) => row.fieldname);
	assert.equal(names.indexOf("business_key"), names.indexOf("technical_section") + 1);
	const operation = meta.fields.find((row) => row.fieldname === "operation");
	assert.ok(!/code/.test(operation.description), operation.description);
});
