const test = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");

const ROOT = path.resolve(__dirname, "..", "..");
const lead = require(path.join(ROOT, "public", "js", "store_guided_lead.js"));
const guided = require(path.join(ROOT, "public", "js", "store_guided_orders.js"));

const OURS = "cb-lead-line";
const THEIRS = "cb-lead-form";

// A form's own element with the parts the rule looks at, and a jQuery that keeps what is listened for.
function form(parts, doc, state) {
	const on = {};
	const classes = new Set();
	const wrapper = {
		querySelector: (selector) => (selector.indexOf(".primary") >= 0 || selector.indexOf(".btn-primary") >= 0 ? parts.main : parts.line) || null,
		classList: { toggle: (name, yes) => (yes ? classes.add(name) : classes.delete(name)) },
	};
	const now = Object.assign({ fresh: false, changed: false }, state);
	const frm = { wrapper: wrapper, doc: Object.assign({ docstatus: 0 }, doc), is_new: () => now.fresh, is_dirty: () => now.changed };
	return { frm, now, on, classes, $: () => ({ on: (event, heard) => ((on[event] = on[event] || []).push(heard)) }) };
}

test("our line's action is the dark button; what was just typed is saved first", () => {
	assert.equal(lead.leads({ line: true, main: true }), OURS);
	assert.equal(lead.leads({ line: true, main: true, changed: true }), THEIRS);
	// A document not saved yet counts as changed in ERPNext. Our "Save the draft" is that very press.
	assert.equal(lead.leads({ line: true, main: true, changed: true, fresh: true }), OURS);
	// Submitted, and somebody else has it: ERPNext's "Create" is not a task for this person.
	assert.equal(lead.leads({ line: true, submitted: true }), OURS);
	// A draft for which our line has no press, and a document of no shop's order: ERPNext's own.
	assert.equal(lead.leads({ line: true }), "");
	assert.equal(lead.leads({ line: false, main: false, submitted: true }), "");
	assert.equal(lead.leads({ line: false, changed: true }), "");
});

test("the form is looked at when the line is drawn and at the first change after it", () => {
	const one = form({ line: {}, main: {} });
	lead.drawn(one.frm, one.$);
	lead.drawn(one.frm, one.$);
	assert.deepEqual([...one.classes], [OURS]);
	assert.equal(one.on.dirty.length, 1);
	one.now.changed = true;
	one.on.dirty[0]();
	assert.deepEqual([...one.classes], [THEIRS]);
	// Saved, and drawn again.
	one.now.changed = false;
	lead.drawn(one.frm, one.$);
	assert.deepEqual([...one.classes], [OURS]);
	// The next document in the same form belongs to no shop: it is ERPNext's form as it always was.
	const parts = { line: null, main: null };
	one.frm.wrapper.querySelector = () => parts.line;
	lead.settle(one.frm);
	assert.deepEqual([...one.classes], []);
	// A form without an element, as in a test bench of Frappe's own: nothing happens.
	lead.settle({ doc: {} });
});

test("each form with a line of ours loads the rule first, and the page file does not carry it", () => {
	const hooks = fs.readFileSync(path.join(ROOT, "hooks.py"), "utf8");
	const everyPage = hooks.slice(hooks.indexOf("app_include_js"), hooks.indexOf("page_js"));
	["store_guided_lead.js", "store_guided_orders.js", "store_guided_after_sale.js"].forEach((name) => assert.ok(!everyPage.includes(name), name));
	assert.match(hooks, /_ORDER_FORM = \[\s*"public\/js\/store_guided_lead\.js",\s*"public\/js\/store_guided_requests\.js",\s*"public\/js\/store_guided_after_sale\.js",\s*"public\/js\/store_guided_orders\.js",\s*"public\/js\/store_guided_form\.js",\s*\]/);
	guided.FORMS.forEach((doctype) => {
		// A payment is a customer's or a supplier's: that form has the line of buying beside this one.
		const files =
			doctype === "Payment Entry"
				? '[*_ORDER_FORM, "public/js/store_guided_requests_form.js"],'
				: // A parcel can hold goods with a serial number: their window stands before the file that starts the line.
					doctype === "Delivery Note"
					? '[*_ORDER_FORM[:-1], "public/js/store_guided_numbers.js", _ORDER_FORM[-1]],'
					: "_ORDER_FORM,";
		assert.ok(hooks.includes('"' + doctype + '": ' + files), doctype);
	});
	const style = fs.readFileSync(path.join(ROOT, "public", "css", "store_guided.css"), "utf8");
	// Both buttons keep their place and their words: only the colours are named.
	[OURS, THEIRS].forEach((name) => assert.ok(style.includes("." + name + " "), name));
	assert.ok(!/cb-lead-[a-z]+ [^{]*\{[^}]*(display|visibility|pointer-events)/.test(style));
});
