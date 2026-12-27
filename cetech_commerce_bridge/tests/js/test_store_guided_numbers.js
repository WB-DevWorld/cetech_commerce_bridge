// The window for serial numbers, batches and expiry dates (public/js/store_guided_numbers.js), without a
// browser: what it shows, what it takes for an answer, and which pieces go where fewer go.
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const test = require("node:test");
const vm = require("node:vm");

const numbers = require("../../public/js/store_guided_numbers.js");

const CREAM = { row: "a", idx: 1, title: "Cream", good: 9, bad: 1, serial: false, batch: true, expiry: true, serials: [], bad_serials: [], batches: [], known: [] };
const DRILL = { row: "b", idx: 2, title: "Drill <b>", good: 2, bad: 0, serial: true, batch: false, expiry: false, serials: ["SN-1", "SN-2"], bad_serials: [], batches: [], known: [] };

// Enough of a page for `read`: boxes found by what they are, inside the part of their row.
function page(parts) {
	const at = (boxes) => ({ querySelector: (css) => boxes[css.match(/data-is="([a-z_]+)"/)[1]] || null });
	const sections = Object.entries(parts).map(([row, part]) => ({
		...at(part.boxes || {}),
		dataset: { row: row },
		querySelectorAll: () => (part.batches || []).map(at),
	}));
	return { querySelectorAll: () => sections };
}
const box = (value) => ({ value: value });
const tick = (checked) => ({ type: "checkbox", checked: checked });

test("a single batch is asked for without a count, a second one brings the boxes for pieces", () => {
	const alone = numbers.lineHtml(CREAM);
	assert.match(alone, /9 good pieces were counted, and 1 damaged or wrong/);
	assert.match(alone, /Batch number on the pack/);
	assert.ok(!alone.includes('data-is="good"'));
	const two = numbers.lineHtml({ ...CREAM, batches: [{ batch: "L1", expiry: "2027-04-03", good: 6, bad: 0 }, { batch: "L2", expiry: "", good: 3, bad: 1 }] });
	assert.equal(two.split('data-is="good"').length, 3);
	assert.equal(two.split('data-is="bad"').length, 3);
	// 03/04 is two days, depending on the country of the browser: the day also stands there in words.
	assert.match(two, /3 Apr 2027/);
	assert.equal(numbers.inWords(""), "");
});

test("the batches a delivery had before its count was corrected are filled in again", () => {
	assert.match(numbers.lineHtml({ ...CREAM, known: [{ batch: "L7", expiry: "2027-04-30", good: 0, bad: 0 }] }), /value="L7"/);
});

test("serial numbers keep their lines, and what a person typed cannot become a part of the page", () => {
	const html = numbers.lineHtml(DRILL);
	assert.match(html, /SN-1&#10;SN-2/);
	assert.match(html, /Drill &lt;b&gt;/);
	assert.match(html, /make some/);
	// A parcel is packed from pieces that have their numbers: none is made up here.
	assert.doesNotMatch(numbers.lineHtml({ ...DRILL, out: true }), /make some/);
	assert.deepEqual(numbers.ourNumbers("PR-7", DRILL, 2, 0), ["PR-7-2-1", "PR-7-2-2"]);
	assert.deepEqual(numbers.ourNumbers("PR-7", DRILL, 1, 2), ["PR-7-2-3"]);
});

test("one batch takes all the pieces, several keep what was typed", () => {
	const batch = (name, good) => ({ batch: box(name), unnumbered: tick(false), expiry: box("2027-04-30"), good: good === undefined ? undefined : box(good), bad: undefined });
	const [cream, drill] = numbers.read(page({ a: { batches: [batch("L1")] }, b: { boxes: { serials: box(" SN-1\n\nSN-2 ") } } }), [CREAM, DRILL]);
	assert.deepEqual(cream.batches, [{ batch: "L1", unnumbered: 0, expiry: "2027-04-30", good: 9, bad: 1 }]);
	assert.deepEqual(drill.serials, ["SN-1", "SN-2"]);
	const [several] = numbers.read(page({ a: { batches: [batch("L1", "6"), batch("L2", "3")] } }), [CREAM]);
	assert.deepEqual(several.batches.map((one) => one.good), ["6", "3"]);
});

// ---- Which pieces go ----

function form(doctype, doc, rows) {
	const calls = [];
	const dialogs = [];
	const scope = {
		frappe: {
			get_doc: (cdt, cdn) => rows.find((row) => row.name === cdn),
			model: {
				set_value: function (cdt, cdn, field, value) {
					calls.push([cdn, field, value]);
					rows.find((row) => row.name === cdn)[field] = value;
					return Promise.resolve();
				},
			},
			msgprint: (words) => calls.push(["said", words]),
			ui: {
				Dialog: function (options) {
					dialogs.push(options);
					return { show() {}, hide() {} };
				},
			},
		},
	};
	const frm = { doctype: doctype, doc: { ...doc, items: rows }, cetech_leads: true, is_new: () => false, save: () => calls.push(["saved"]) };
	return { frm, scope, calls, dialogs };
}
const drills = (qty) => ({ doctype: "x", name: "r1", item_code: "DRILL", qty: qty, conversion_factor: 1, serial_no: "SN-1\nSN-2\nSN-3" });

test("a smaller quantity asks which pieces, once, and only where our line stands", () => {
	const { frm, scope, dialogs } = form("Stock Entry", {}, [drills(2)]);
	numbers.fewer(frm, "x", "r1", scope);
	numbers.fewer(frm, "x", "r1", scope);
	assert.equal(dialogs.length, 1);
	assert.equal(dialogs[0].title, "Which pieces go to the shelf?");
	const brought = form("Stock Entry", {}, [{ ...drills(2), t_warehouse: "Front Shop - C" }]);
	numbers.fewer(brought.frm, "x", "r1", brought.scope);
	assert.equal(brought.dialogs[0].title, "Which pieces go to Front Shop - C?");
	assert.deepEqual(dialogs[0].fields[0].options.map((one) => one.value), ["SN-1", "SN-2", "SN-3"]);
	const other = form("Stock Entry", {}, [drills(2)]);
	other.frm.cetech_leads = false;
	assert.equal(numbers.fewer(other.frm, "x", "r1", other.scope), undefined);
	// As many pieces as numbers: nothing to ask.
	const same = form("Stock Entry", {}, [drills(3)]);
	assert.equal(numbers.fewer(same.frm, "x", "r1", same.scope), undefined);
	// Goods that are being counted in: the line asks for their numbers once the count is saved.
	const counting = form("Purchase Receipt", {}, [drills(2)]);
	assert.equal(numbers.fewer(counting.frm, "x", "r1", counting.scope), undefined);
});

test("what came back stays a minus, with the numbers that were ticked, and the form is saved", async () => {
	const { frm, scope, calls, dialogs } = form("Delivery Note", { is_return: 1 }, [drills(-1)]);
	numbers.askWhich(frm, scope);
	assert.equal(dialogs[0].title, "Which pieces came back?");
	dialogs[0].primary_action({ go_0: [] });
	assert.equal(calls[0][0], "said");
	await dialogs[0].primary_action({ go_0: ["SN-1", "SN-3"] });
	assert.deepEqual(calls.slice(1), [["r1", "serial_no", "SN-1\nSN-3"], ["r1", "qty", -2], ["saved"]]);
});

// ---- On the page ----

// A form's files run when its first record is opened, one form after the other on the same page. The way of
// the goods starts at a form that moves none (a Purchase Order, a Sales Order), so the files that start the
// lines have run before the window's file is there. Found on a phone, where the button then did nothing.
function browser() {
	const on = {};
	const opened = [];
	const context = vm.createContext({
		console: console,
		__: (words) => words,
		frappe: {
			ui: {
				form: {
					on: function (doctype, handlers) {
						Object.keys(handlers).forEach((event) => ((on[doctype] = on[doctype] || {})[event] = (on[doctype][event] || []).concat(handlers[event])));
					},
				},
			},
			call: function (asked) {
				opened.push(asked.method.split(".").pop() + " " + asked.args.name);
				return Promise.resolve({ message: [] });
			},
		},
	});
	context.window = context;
	const hooks = fs.readFileSync(path.join(__dirname, "../../hooks.py"), "utf8");
	const list = (name) => hooks.match(new RegExp("\\n" + name + " = \\[([\\s\\S]*?)\\n\\]"))[1].match(/public\/js\/[a-z_]+\.js/g);
	const numbered = (files) => [...files.slice(0, -1), "public/js/store_guided_numbers.js", files[files.length - 1]];
	const load = (files) => files.forEach((file) => vm.runInContext(fs.readFileSync(path.join(__dirname, "../..", file), "utf8"), context, { filename: file }));
	return { context, on, opened, load, numbered, buying: list("_BUYING_FORM"), selling: list("_ORDER_FORM") };
}

test("the window opens on a receipt that was made from its Purchase Order", async () => {
	const page = browser();
	page.load(page.buying);
	// What stands over every form from now on: the first one's.
	const lines = page.context.storeGuidedRequestsForm;
	page.load(page.numbered(page.buying));
	const frm = { doctype: "Purchase Receipt", doc: { name: "PR-1", items: [] }, is_dirty: () => false };
	await lines.act(frm, page.context, { kind: "numbers" });
	assert.deepEqual(page.opened, ["window PR-1"]);
	assert.equal(page.on["Stock Entry Detail"].qty.length, 1);
	// The move and the parcel come later on the same page: nothing is asked twice.
	page.load(page.numbered(page.buying));
	page.load(page.numbered(page.selling));
	assert.equal(page.on["Stock Entry Detail"].qty.length, 1);
	assert.equal(page.on["Delivery Note Item"].qty.length, 1);
});

test("a parcel's Delivery Note asks for its pieces also after its Sales Order was open", () => {
	const page = browser();
	page.load(page.selling);
	assert.equal(page.context.storeGuidedNumbers, undefined);
	page.load(page.numbered(page.selling));
	assert.equal(page.on["Delivery Note Item"].qty.length, 1);
	assert.equal(typeof page.context.storeGuidedNumbers.open, "function");
});
