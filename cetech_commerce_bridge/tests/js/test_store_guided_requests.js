const test = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");

const APP = path.resolve(__dirname, "..", "..");
const guided = require(path.join(APP, "public", "js", "store_guided_requests.js"));
const form = require(path.join(APP, "public", "js", "store_guided_requests_form.js"));
const python = fs.readFileSync(path.join(APP, "guided", "requests.py"), "utf8");
const source = ["store_guided_requests.js", "store_guided_requests_form.js"].map((file) => fs.readFileSync(path.join(APP, "public", "js", file), "utf8")).join("\n");

const FORMS = ["Material Request", "Request for Quotation", "Supplier Quotation", "Purchase Order", "Purchase Receipt", "Stock Entry", "Purchase Invoice", "Payment Entry"];
const MAKE_ORDER = "cetech_commerce_bridge.guided.once.order";
const MAKE_RECEIPT = "cetech_commerce_bridge.guided.once.receive";

const step = (key, label, number, state, more) => Object.assign({ key: key, label: label, number: number, state: state, note: null, shown: false, said: [], facts: [], records: [] }, more);
const next = (more) => Object.assign({ key: "tell", step: "told", state: "here", queue: "tell", title: "Tell Ama Mensah", why: "The goods are at Front Shop.", mine: true, who: null, then: null, action: { kind: "press", method: "cetech_commerce_bridge.customer_requests.customer_told", label: "Customer Told", does: "Marks the request as told." }, also: [] }, more);
const request = (more) =>
	Object.assign(
		{
			name: "ASK-1",
			goods: "2 × Claw Hammer",
			for_whom: "for Ama Mensah",
			company: "Example Trading",
			place: "Front Shop",
			status: "In stock",
			finished: false,
			next: next(),
			steps: [step("asked", "Asked for", 1, "done"), step("checked", "Checked against stock", 2, "done"), step("ordered", "Ordered", 3, "done"), step("came", "Goods came", 4, "done"), step("told", "Customer told", 5, "here", { shown: true })],
			happened: [],
			product: null,
			onward: null,
			may_close: true,
			queue: { key: "tell", title: "Customers to tell" },
		},
		more
	);
const banner = (task, more) =>
	Object.assign(
		{
			station: "request",
			about: "1 customer waits for 2 × Claw Hammer.",
			requests: [{ name: "ASK-1", title: "2 × Claw Hammer · for Ama Mensah", status: "On a Material Request", go: "request/ASK-1" }],
			more: 0,
			task: Object.assign({ title: "Check it, then place the order", why: "Once it is submitted the goods are on order.", mine: true, who: null, action: { kind: "submit", label: "Place the order", does: "Submits this Purchase Order." }, also: [] }, task),
			back: { doctype: "Material Request", name: "MAT-MR-1", label: "Back to Material Request MAT-MR-1" },
			return: { go: "request/ASK-1", label: "Return to the request of Ama Mensah" },
		},
		more
	);

// The PIM's picture of the way, as far as these pages use it.
function withJourney(run) {
	globalThis.pimJourney = {
		strip: (station) => '<nav class="pim-way" data-station="' + station + '"></nav>',
		steps: (rows, options) => '<ol class="pim-steps" data-act="' + options.act + '">' + rows.map((row) => '<li data-step="' + row.key + '">' + row.label + "</li>").join("") + "</ol>",
		stateWords: (state) => ({ done: "Done", here: "You are here", todo: "To do", waiting: "Waiting", blocked: "Blocked", open: "Needs a look" })[state] || "",
	};
	try {
		return run();
	} finally {
		delete globalThis.pimJourney;
	}
}

test("the pages work where the PIM's picture of the way is not there, and show nothing in its place", () => {
	const html = guided.requestHtml(request(), null, null);
	assert.ok(!html.includes("pim-way") && !html.includes("pim-steps") && !html.includes("undefined"));
	// The steps are still there, as a plain numbered row: each opens its step and says where it stands.
	assert.match(html, /<ol class="sg-steps cb-plain-steps" aria-label="The steps of this request">/);
	assert.match(html, /<button type="button" class="cb-btn link" data-act="rq-step" data-step="asked"><strong>Asked for<\/strong> · Done<\/button>/);
	assert.match(html, /data-act="rq-step" data-step="told" aria-current="step"><strong>Customer told<\/strong> · You are here · shown below<\/button>/);
	assert.equal(html.split('data-act="rq-step"').length - 1, 5);
	assert.match(html, /Tell Ama Mensah/);
	assert.match(html, /Return to Customers to tell/);
	assert.ok(!form.bannerHtml(banner()).includes("undefined"));
});

test("where it is there, the whole way and the request's steps are drawn by it", () => {
	withJourney(() => {
		const html = guided.requestHtml(request(), null, null);
		assert.match(html, /class="pim-way" data-station="request"/);
		assert.match(html, /class="pim-steps" data-act="rq-step"/);
		assert.match(form.bannerHtml(banner({}, { station: "receiving" })), /data-station="receiving"/);
	});
});

test("what a customer or a member of staff typed is never read as markup", () => {
	const row = guided.rowHtml({ title: "Tell <b>Ama</b>", line: '1 × "<script>"', late: null, needed: null, go: "request/ASK-1" });
	assert.ok(!row.includes("<b>Ama") && !row.includes("<script>"));
	const page = guided.requestHtml(request({ goods: "<img src=x>", happened: [{ when: "1 Dec", who: "<i>Kofi</i>", text: "<script>x</script>" }] }), null, null);
	assert.ok(!page.includes("<img") && !page.includes("<i>Kofi") && !page.includes("<script>"));
	assert.ok(!form.bannerHtml(banner({ title: "<b>x</b>" })).includes("<b>x</b>"));
});

test("a row carries its whole press: a task opens in one press from the first page", () => {
	const made = guided.rowHtml({ title: "Order the goods", line: "2 × Kettle", go: "request/ASK-1", action: { kind: "make", method: MAKE_ORDER, doctype: "Material Request", name: "MAT-MR-1" } });
	assert.match(made, /data-rq="make"/);
	assert.ok(made.includes('data-method="' + MAKE_ORDER + '"') && made.includes('data-name="MAT-MR-1"'));
	assert.ok(!made.includes("data-go"));
	assert.match(guided.rowHtml({ title: "Tell Ama", line: "", go: "request/ASK-1" }), /data-go="request\/ASK-1"/);
});

test("a day that has passed is a warning, a day that has not is a plain fact", () => {
	const late = guided.rowHtml({ title: "Tell Ama", line: "2 × Hammer", late: "Needed by 1 Dec: that day has passed", needed: null, go: "x" });
	assert.match(late, /class="cb-why">Needed by 1 Dec: that day has passed/);
	const soon = guided.rowHtml({ title: "Tell Ama", line: "2 × Hammer", late: null, needed: "Needed by 9 Dec", go: "x" });
	assert.ok(!soon.includes("cb-why"));
	assert.match(soon, /class="cb-muted">2 × Hammer · Needed by 9 Dec/);
});

test("a row this person cannot finish says who does it, on the row", () => {
	const words = "Someone with the Purchase User role makes and submits the Purchase Receipt. <ERPNext> refuses it.";
	const stuck = guided.rowHtml({ title: "Receive the goods", line: "Purchase Order PO-1", late: null, needed: "Expected by 9 Dec", stuck: words, action: { kind: "open", doctype: "Purchase Order", name: "PO-1", label: "Open the Purchase Order" } });
	assert.match(stuck, /class="cb-why">Someone with the Purchase User role makes and submits the Purchase Receipt\. &lt;ERPNext&gt; refuses it\./);
	assert.ok(!guided.rowHtml({ title: "Receive the goods", line: "Purchase Order PO-1", stuck: null, go: "x" }).includes("cb-why"));
});

test("the first page shows a person's lists, the way to all of a long one, and one line for what others have", () => {
	const group = { key: "tell", title: "Customers to tell", count: 9, rows: [{ title: "Tell Ama", line: "", go: "request/ASK-1" }] };
	const html = guided.homeHtml({ takes: true, mine: 9, groups: [group], waiting: { key: "waiting", title: "Requests that wait for someone else", count: 4 } });
	assert.ok(html.indexOf('data-rq="new"') < html.indexOf("Customers to tell"));
	assert.match(html, /data-go="requests\/tell">See all 9/);
	assert.match(html, /data-go="requests\/waiting"/);
	assert.match(html, /Each one says who has it now\./);
	const reader = guided.homeHtml({ takes: false, mine: 0, groups: [], waiting: { key: "waiting", title: "x", count: 0 } });
	assert.equal(reader, "");
	assert.equal(guided.homeHtml(null), "");
});

test("a request's page has one main button, with what it does under it", () => {
	const html = guided.requestHtml(request({ next: next({ also: [{ kind: "open", doctype: "Purchase Order", name: "PO-1", label: "Open Purchase Order PO-1" }] }) }), null, null);
	assert.equal(html.match(/cb-btn primary/g).length, 1);
	assert.match(html, /What you do next/);
	assert.ok(html.indexOf("Customer Told") < html.indexOf("Marks the request as told."));
});

test("a task that is somebody else's shows who has it and how this person will know, and nothing to press", () => {
	const theirs = next({ mine: false, action: null, who: "A buyer orders the goods.", then: "You get a note under the bell.", state: "waiting" });
	const html = guided.nextHtml(theirs, null);
	assert.ok(!html.includes("cb-btn"));
	assert.match(html, /What happens next/);
	assert.match(html, /Who has it now:<\/strong> A buyer orders the goods\./);
	assert.match(html, /You get a note under the bell\./);
});

test("what a press did is said only when the page is drawn with the server's answer", () => {
	assert.ok(!guided.nextHtml(next(), null).includes("cb-receipt"));
	assert.match(guided.nextHtml(next(), "Done. It now stands as: Customer told."), /role="status">Done\. It now stands as: Customer told\./);
});

test("a step that is looked at offers the way back to the step the request stands at", () => {
	const steps = request().steps;
	const earlier = guided.stepHtml(steps[2], 5, steps[4]);
	assert.match(earlier, /data-rq="step" data-key="told">‹ Back to Customer told/);
	assert.ok(!guided.stepHtml(steps[4], 5, steps[4]).includes("Back to"));
});

test("a record of the buying is a button only for a person who may open it", () => {
	const open = step("ordered", "Ordered", 3, "done", { records: [{ doctype: "Purchase Order", name: "PO-1", words: "Purchase Order PO-1: To Receive", made: "made on 1 Dec by Kofi", open: true }] });
	assert.match(guided.stepHtml(open, 5, null), /data-rq="open" data-doctype="Purchase Order" data-name="PO-1"/);
	const closed = step("ordered", "Ordered", 3, "done", { records: [{ doctype: "Purchase Order", name: "PO-1", words: "Purchase Order PO-1: To Receive", made: null, open: false }] });
	const html = guided.stepHtml(closed, 5, null);
	assert.ok(!html.includes("data-rq") && html.includes("Purchase Order PO-1: To Receive"));
});

test("after the last customer is told, the next one is one press away", () => {
	const html = guided.requestHtml(request({ status: "Customer told", finished: true, next: next({ state: "done", action: null, title: "Finished: the customer was told" }), onward: { title: "Tell Kofi Boateng", go: "request/ASK-2" } }), null, null);
	assert.match(html, /data-go="request\/ASK-2">Next: Tell Kofi Boateng/);
	assert.equal(html.match(/cb-btn primary/g).length, 1);
	assert.match(html, /Where it stands/);
});

test("the banner on a form has one main button, the step before and the way back to the request", () => {
	const html = form.bannerHtml(banner());
	assert.equal(html.match(/btn-primary/g).length, 1);
	assert.match(html, /data-rq="do">Place the order/);
	assert.match(html, /data-rq="back">‹ Back to Material Request MAT-MR-1/);
	assert.match(html, /data-go="request\/ASK-1">Return to the request of Ama Mensah/);
	assert.match(html, /Submits this Purchase Order\./);
	assert.match(html, /1 customer waits for 2 × Claw Hammer\./);
});

test("the banner of a step that is somebody else's names them and offers only the ways back", () => {
	const html = form.bannerHtml(banner({ mine: false, action: null, who: "A storekeeper receives the goods when they come.", then: "Nothing for you to do here." }));
	assert.ok(!html.includes("btn-primary") && !html.includes('data-rq="do"'));
	assert.match(html, /What happens next/);
	assert.match(html, /A storekeeper receives the goods when they come\. Nothing for you to do here\./);
	assert.match(html, /Return to the request of Ama Mensah/);
});

test("a button that submits asks in its own words, and gives ERPNext its question back", () => {
	const asked = [];
	const confirm = (words, yes) => (asked.push(words), yes && yes());
	const frappe = { confirm: confirm };
	// ERPNext's own savesubmit: it asks its question, then submits on a yes.
	const frm = {
		doctype: "Purchase Receipt",
		docname: "MAT-PRE-2026-00001",
		submitted: 0,
		savesubmit() {
			frappe.confirm("Permanently Submit MAT-PRE-2026-00001?", () => (this.submitted += 1));
		},
	};
	form.act(frm, { frappe: frappe }, { kind: "submit", label: "Put the goods into stock" });
	assert.deepEqual(asked, ["Put the goods into stock? After this, Purchase Receipt MAT-PRE-2026-00001 cannot be changed, only cancelled."]);
	assert.equal(frm.submitted, 1);
	assert.equal(frappe.confirm, confirm, "ERPNext's question is its own again");
	// The form's own Submit button, pressed afterwards, asks as ERPNext always does.
	frm.savesubmit();
	assert.equal(asked[1], "Permanently Submit MAT-PRE-2026-00001?");
});

test("ERPNext's question is given back when it refuses before it asks, and a button without a name asks as ERPNext does", () => {
	const confirm = () => {};
	const frappe = { confirm: confirm };
	const refused = {
		doctype: "Purchase Order",
		docname: "PUR-ORD-2026-00001",
		savesubmit() {
			throw new Error("No permission to Submit");
		},
	};
	assert.throws(() => guided.submitAsking(refused, frappe, "Place the order"), /No permission/);
	assert.equal(frappe.confirm, confirm);
	const asked = [];
	const plain = { savesubmit: () => frappe2.confirm("Permanently Submit X?") };
	const frappe2 = { confirm: (words) => asked.push(words) };
	guided.submitAsking(plain, frappe2, "");
	assert.deepEqual(asked, ["Permanently Submit X?"]);
});

test("the banner's button does what ERPNext's own buttons do, and nothing else", () => {
	const calls = [];
	const frm = { savesubmit: () => calls.push("submit"), save: () => calls.push("save"), events: { make_purchase_order: () => calls.push("order") } };
	const scope = { frappe: { model: { open_mapped_doc: (args) => calls.push(args) }, set_route: (...parts) => calls.push(parts) } };
	form.act(frm, scope, { kind: "submit" });
	form.act(frm, scope, { kind: "save" });
	form.act(frm, scope, { kind: "make", method: MAKE_ORDER });
	form.act(frm, scope, { kind: "make", method: MAKE_RECEIPT });
	form.act(frm, scope, { kind: "link", href: "/desk/pim-home/product/claw_hammer" });
	assert.deepEqual(calls.slice(0, 3), ["submit", "save", "order"]);
	// A receipt is opened as the Purchase Order's own Create button opens it: no links looked up again.
	assert.deepEqual(calls[3], { method: MAKE_RECEIPT, frm: frm });
	assert.deepEqual(calls[4], ["pim-home", "product", "claw_hammer"]);
});

// Suppliers' prices (guided/prices.py).
const PRICES = {
	station: "request",
	about: null,
	requests: [],
	more: 0,
	back: null,
	return: { go: "", label: "Return to Orders and Shops" },
	task: {
		title: "Compare the prices, then order from one supplier",
		why: "Every supplier you asked has answered.",
		mine: true,
		who: null,
		action: { kind: "make", method: "x.order_from", doctype: "Supplier Quotation", name: "SQ-1", label: "Order from Kojo", does: "Opens a new Purchase Order." },
		also: [],
		answers: [
			{ title: "Kojo <b>", price: "GHS 40.00", line: "for all of it", lowest: true, action: null },
			{ title: "Efua", price: "GHS 48.00", line: "for all of it", lowest: false, action: { kind: "make", method: "x.order_from", doctype: "Supplier Quotation", name: "SQ-2", label: "Order from Efua instead" } },
		],
	},
};

test("the prices stand side by side, with one main button and a light one beside each other price", () => {
	const html = form.bannerHtml(PRICES);
	assert.equal(html.match(/btn-primary/g).length, 1);
	assert.match(html, /btn-primary btn-sm" data-rq="do">Order from Kojo</);
	assert.equal(html.match(/data-rq="price"/g).length, 1);
	assert.match(html, /data-rq="price" data-index="1">Order from Efua instead</);
	assert.equal(html.match(/cb-lowest/g).length, 1);
	assert.ok(html.indexOf("cb-lowest") < html.indexOf("Efua"));
	assert.ok(html.includes("Kojo &lt;b&gt;") && !html.includes("Kojo <b>"));
	assert.equal(form.pricesHtml([]), "");
	assert.equal(form.pricesHtml(undefined), "");
});

test("an order is made from the price that was chosen, not from the form that is open", () => {
	const calls = [];
	const frm = { doc: { name: "RFQ-1" }, events: {} };
	const scope = { frappe: { model: { open_mapped_doc: (args) => calls.push(args) }, set_route: (...parts) => calls.push(parts) } };
	form.act(frm, scope, PRICES.task.answers[1].action);
	assert.deepEqual(calls[0], { method: "x.order_from", source_name: "SQ-2", run_link_triggers: true });
	// The Material Request behind the prices, from the way past them.
	form.act(frm, scope, { kind: "make", method: MAKE_ORDER, doctype: "Material Request", name: "MR-1" });
	assert.equal(calls[1].source_name, "MR-1");
	form.act(frm, scope, { kind: "report", report: "Supplier Quotation Comparison", filters: { request_for_quotation: "RFQ-1" } });
	assert.deepEqual(calls[2], ["query-report", "Supplier Quotation Comparison", { request_for_quotation: "RFQ-1" }]);
});

test("a supplier's price opens as ERPNext makes it for that supplier, and nothing is saved", () => {
	const calls = [];
	const frappe = {
		call: (options) => { calls.push(["call", options.method, options.args]); options.callback({ message: { doctype: "Supplier Quotation", name: "new-1" } }); },
		model: { sync: (doc) => calls.push(["sync", doc.name]) },
		set_route: (...parts) => calls.push(parts),
	};
	form.act({ doc: { name: "RFQ-1" } }, { frappe: frappe }, { kind: "answer", method: "make_it", name: "RFQ-1", supplier: "Efua" });
	assert.deepEqual(calls, [
		["call", "make_it", { source_name: "RFQ-1", for_supplier: "Efua" }],
		["sync", "new-1"],
		["Form", "Supplier Quotation", "new-1"],
	]);
});

test("asking the suppliers takes off the e-mail that ERPNext could not send, before it submits", () => {
	const calls = [];
	const frm = { doc: {}, savesubmit: () => calls.push("submit") };
	const scope = { frappe: { model: { set_value: (...parts) => calls.push(parts) } } };
	form.act(frm, scope, { kind: "submit", untick: ["row-1"] });
	assert.deepEqual(calls, [["Request for Quotation Supplier", "row-1", "send_email", 0], "submit"]);
	form.act(frm, scope, { kind: "submit", untick: [] });
	assert.equal(calls.length, 3);
});

test("what came damaged goes to the warehouse for it, and a person's own choice stays", () => {
	const put = [], said = [];
	const row = { rejected_qty: 1 };
	const scope = { frappe: { get_doc: () => row, show_alert: (alert) => said.push(alert.message), model: { set_value: (...parts) => put.push(parts) } } };
	const frm = { cetech_damaged: "Damaged on Arrival - CB", doc: {} };
	form.rejected(frm, "Purchase Receipt Item", "r1", scope);
	assert.deepEqual(put, [["Purchase Receipt Item", "r1", "rejected_warehouse", "Damaged on Arrival - CB"]]);
	assert.deepEqual(said, ["What came damaged or wrong goes to Damaged on Arrival - CB."]);
	form.rejected(Object.assign({}, frm, { doc: { rejected_warehouse: "Quarantine - CB" } }), "Purchase Receipt Item", "r1", scope);
	form.rejected(Object.assign({}, frm, { cetech_damaged: null }), "Purchase Receipt Item", "r1", scope);
	row.rejected_warehouse = "Quarantine - CB";
	form.rejected(frm, "Purchase Receipt Item", "r1", scope);
	Object.assign(row, { rejected_qty: 0, rejected_warehouse: "" });
	form.rejected(frm, "Purchase Receipt Item", "r1", scope);
	assert.equal(put.length, 1);
});

test("the banner opens a record that somebody began, and asks about a return as a return", () => {
	const went = [];
	const scope = { frappe: { set_route: (...parts) => went.push(parts) } };
	form.act({}, scope, { kind: "open", doctype: "Stock Entry", name: "MAT-STE-1" });
	assert.deepEqual(went, [["Form", "Stock Entry", "MAT-STE-1"]]);
	assert.match(source, /if \(frm\.doc\.is_return\) args\.kind = "Return";/);
	assert.match(python, /RETURN = "Return"/);
});

test("some are damaged or wrong: the rows are written from one number", () => {
	const place = "Damaged on Arrival - CB";
	const rows = [
		{ doctype: "Stock Entry Detail", name: "a", item_code: "HAMMER", item_name: "Claw Hammer", qty: 3, uom: "Nos", stock_uom: "Nos", conversion_factor: 1, s_warehouse: "To Check", t_warehouse: "Shop", reference_purchase_receipt: "PR-1", material_request: "MR-1" },
		{ doctype: "Stock Entry Detail", name: "b", item_code: "SAW", qty: 2, uom: "Carton", stock_uom: "Nos", conversion_factor: 6, s_warehouse: "To Check", t_warehouse: "Shop" },
		{ doctype: "Stock Entry Detail", name: "c", item_code: "FILE", qty: 1, uom: "Nos", stock_uom: "Nos", s_warehouse: "To Check", t_warehouse: "Shop" },
	];
	const found = form.split(rows, [1, 1, 1], place);
	assert.deepEqual(
		found.changed.map((one) => [one.row.name, one.field, one.value]),
		[["a", "qty", 2], ["b", "qty", 1], ["c", "t_warehouse", place]]
	);
	assert.equal(found.added.length, 2);
	assert.deepEqual([found.added[0].qty, found.added[0].t_warehouse, found.added[0].reference_purchase_receipt, found.added[0].s_warehouse], [1, place, "PR-1", "To Check"]);
	assert.equal(found.added[0].material_request, undefined, "nobody asked for broken goods");
	assert.equal(found.added[1].transfer_qty, 6, "one carton is six pieces");
	assert.equal(found.numbers, false);
	assert.deepEqual(form.split(rows, [undefined, 0, ""], place), { changed: [], added: [], numbers: false });
	assert.equal(form.tooMany(rows, [4, 1, 0])[0].name, "a");
	assert.equal(form.tooMany(rows, [-1, 1, 0])[0].name, "a");
	assert.equal(form.tooMany(rows, [3, undefined, 0]).length, 0);
	const numbered = form.split([{ name: "s", qty: 2, serial_no: "S1\nS2", item_code: "DRILL" }], [1], place);
	assert.equal(numbered.numbers, true);
	assert.deepEqual(numbered.changed.map((one) => one.field), ["qty", "serial_no", "serial_and_batch_bundle"]);
});

test("the window asks once for each kind of goods and never takes more than there are", async () => {
	const place = "Damaged on Arrival - CB";
	const rows = [{ doctype: "Stock Entry Detail", name: "a", item_code: "HAMMER", item_name: "Claw <b>Hammer", qty: 3, uom: "Nos", stock_uom: "Nos", t_warehouse: "Shop" }, { name: "b", item_code: "HAMMER", qty: 1, t_warehouse: place }];
	const said = [];
	const set = [];
	let shown = null;
	function Dialog(options) {
		shown = options;
		this.show = () => {};
		this.hide = () => said.push("hidden");
	}
	const scope = { frappe: { ui: { Dialog: Dialog }, msgprint: (text) => said.push(text), model: { set_value: (...one) => (set.push(one), Promise.resolve()) } } };
	const frm = { doc: { items: rows }, added: [], add_child: (_field, row) => frm.added.push(row), dirty: () => (frm.changed = true), refresh_field: () => {}, is_new: () => false };
	form.act(frm, scope, { kind: "apart", place: place });
	assert.deepEqual(shown.fields.map((field) => field.fieldname), ["intro", "bad_0"], "a row that is apart already is not asked about");
	assert.equal(shown.fields[1].label, "Claw &lt;b&gt;Hammer (3 on this move)");
	shown.primary_action({ bad_0: 4 });
	assert.match(said[0], /There are only 3 of/);
	assert.equal(set.length, 0);
	await shown.primary_action({ bad_0: 1 });
	assert.deepEqual(set, [["Stock Entry Detail", "a", "qty", 2]]);
	assert.deepEqual([frm.added.length, frm.added[0].qty, frm.changed], [1, 1, true]);
	assert.equal(form.act({ doc: { items: [] } }, scope, { kind: "apart", place: place }), undefined);
});

test("the supplier's new day is asked for in one box, and the order says it afterwards", () => {
	let shown = null;
	const did = [];
	const calls = [];
	function Dialog(options) {
		shown = options;
		this.show = () => did.push("shown");
		this.hide = () => did.push("hidden");
	}
	const scope = { frappe: { ui: { Dialog: Dialog }, call: (options) => (calls.push(options), options.callback({ message: { said: "The goods are expected by <b>5 Jan</b> now." } })), show_alert: (one) => did.push(one.message) } };
	const frm = { doc: { name: "PUR-ORD-1" }, reload_doc: () => did.push("read again") };
	form.act(frm, scope, { kind: "day" });
	assert.deepEqual(shown.fields.map((field) => [field.fieldname, field.fieldtype, field.reqd]), [["day", "Date", 1]]);
	shown.primary_action({ day: "2027-01-05" });
	assert.deepEqual([calls[0].method, calls[0].args], ["cetech_commerce_bridge.guided.late.new_day", { name: "PUR-ORD-1", day: "2027-01-05" }]);
	assert.deepEqual(did, ["shown", "hidden", "The goods are expected by &lt;b&gt;5 Jan&lt;/b&gt; now.", "read again"]);
});

test("a request that was just written down goes to its own page, a later save stays", () => {
	const routes = [];
	const scope = { setTimeout: (run) => run(), frappe: { set_route: (...parts) => routes.push(parts) } };
	form.afterFirstSave({ cetech_first_save: true, is_new: () => false, doc: { name: "ASK-1" } }, scope);
	form.afterFirstSave({ cetech_first_save: false, is_new: () => false, doc: { name: "ASK-2" } }, scope);
	assert.deepEqual(routes, [["store-home", "request", "ASK-1"]]);
});

test("the request's full form says what to do on a new one and leads back from a saved one", () => {
	assert.match(form.onRequestHtml({ __islocal: 1 }), /then save/);
	assert.match(form.onRequestHtml({ __islocal: 1 }), /data-go="">Return to Orders and Shops/);
	assert.match(form.onRequestHtml({ name: "ASK-1" }), /data-go="request\/ASK-1">‹ Return to this request&#39;s page/);
});

test("the pages ask the server's own functions, and make new records by ERPNext's own", () => {
	const open = (name) => new RegExp("@frappe\\.whitelist\\([^)]*\\)\\n(?:@.+\\n)*def " + name + "\\(").test(python);
	for (const name of ["request", "queue", "banner", "choose_item"]) {
		assert.ok(open(name), name);
		assert.ok(source.includes('METHOD + "' + name + '"'), name);
	}
	// A press whose function the server names on the button itself.
	assert.ok(open("check_again") && python.includes('"cetech_commerce_bridge.guided.requests.check_again"'));
	assert.ok(python.includes('"' + MAKE_ORDER + '"') && python.includes('"' + MAKE_RECEIPT + '"'));
	assert.ok(source.includes('"' + MAKE_ORDER + '"') && source.includes('"' + MAKE_RECEIPT + '"'));
	assert.deepEqual(form.FORMS, FORMS);
	// What the presses of the market and of accounts make: each is there, and may be called from a page.
	for (const [file, name] of [["market", "order_from"], ["market", "receipt_from"], ["bills", "bill_for"], ["bills", "payment_for"], ["bring", "to_bring"]]) {
		const text = fs.readFileSync(path.join(APP, "guided", file + ".py"), "utf8");
		const method = "cetech_commerce_bridge.guided." + file + "." + name;
		assert.match(text, new RegExp("@frappe\\.whitelist\\(\\)\\ndef " + name + "\\("), name);
		assert.ok(text.includes('"' + method + '"') && source.includes('"' + method + '"'), method);
		// Opened as it was made: ERPNext would look the supplier's tax up again.
		assert.deepEqual(guided.mapped(method, { source_name: "X" }), { method: method, source_name: "X" });
	}
});

test("the pages inside the first page are the request and the lists", () => {
	assert.ok(guided.shows("request") && guided.shows("requests") && !guided.shows("orders"));
	const asked = [];
	const call = (method, args) => asked.push([method, args]);
	guided.load(call, ["store-home", "request", "ASK-1"]);
	guided.load(call, ["store-home", "requests", "tell"]);
	guided.load(call, ["store-home", "requests"]);
	assert.deepEqual(asked, [
		["cetech_commerce_bridge.guided.requests.request", { name: "ASK-1" }],
		["cetech_commerce_bridge.guided.requests.queue", { group: "tell" }],
		["cetech_commerce_bridge.guided.requests.queue", { group: "" }],
	]);
});

test("the forms' part is loaded by the forms it serves and by no other page", () => {
	const hooks = fs.readFileSync(path.join(APP, "hooks.py"), "utf8");
	const everyPage = hooks.slice(hooks.indexOf("app_include_js"), hooks.indexOf("page_js"));
	assert.ok(!everyPage.includes("store_guided_requests"));
	// Orders and Shops has the shared part, and each form has it before its own. Before both stands the
	// rule for one dark button, which the banner asks once it is drawn.
	assert.match(hooks, /"store-home": \[\s*"public\/js\/store_guided_requests\.js",\s*"public\/js\/store_guided_list\.js",\s*"public\/js\/store_guided_after_sale\.js",\s*"public\/js\/store_guided_orders\.js",\s*"public\/js\/store_guided_runs\.js",\s*\]/);
	assert.match(hooks, /_BUYING_FORM = \[\s*"public\/js\/store_guided_lead\.js",\s*"public\/js\/store_guided_requests\.js",\s*"public\/js\/store_guided_list\.js",\s*"public\/js\/store_guided_requests_form\.js",\s*\]/);
	const forms = hooks.slice(hooks.indexOf("doctype_js"));
	form.FORMS.concat(["Bridge Customer Request"]).forEach((doctype) => {
		// A payment loads the shared files with the order's line, and this line after them.
		// Where goods come in or move, the window for their numbers stands before it.
		const numbered = ["Purchase Receipt", "Stock Entry"].includes(doctype);
		const files = doctype === "Payment Entry" ? '_ORDER_FORM, \\*_BUYING_FORM\\[-2:' : numbered ? "_NUMBERED_FORM" : "_BUYING_FORM";
		assert.match(forms, new RegExp('"' + doctype + '": \\[?[^\\]\\n]*' + files), doctype);
	});
	// Every name it takes from the shared file is there: a missing one would stop the banner.
	assert.match(hooks, /_NUMBERED_FORM = \[\*_BUYING_FORM\[:-1\], "public\/js\/store_guided_numbers\.js", _BUYING_FORM\[-1\]\]/);
	const taken = source.match(/const \{ ([^}]+) \} = shared/)[1].split(", ");
	taken.forEach((name) => assert.notEqual(guided[name], undefined, name));
	const on = [];
	globalThis.frappe = { ui: { form: { on: (doctype) => on.push(doctype) } } };
	try {
		form.wire();
	} finally {
		delete globalThis.frappe;
	}
	assert.deepEqual(on, [...FORMS, "Purchase Order", "Purchase Receipt", "Purchase Invoice", "Purchase Receipt Item", "Bridge Customer Request"]);
});

test("a Stock Entry says where its goods go from and to, and by which receipt they came", () => {
	// The server tells a move out of the checking area from every other Stock Entry by these alone.
	const asks = fs.readFileSync(path.join(APP, "public/js/store_guided_requests_form.js"), "utf8");
	assert.match(asks, /if \(frm\.doc\.purpose\) args\.kind = frm\.doc\.purpose;/);
	for (const field of ["s_warehouse", "t_warehouse", "reference_purchase_receipt"]) {
		assert.ok(asks.includes(field + ": row." + field), field);
		assert.ok(python.includes('row.get("' + field + '")'), field);
	}
});

// A customer asks for a product that is new to us (new_products.py).
test("somebody who only waits still has the light ways out, and no highlighted button", () => {
	const wait = next({
		state: "waiting",
		mine: false,
		who: "Somebody who adds products.",
		then: "Nothing for you to do here.",
		action: null,
		also: [{ kind: "item", label: "We sell it already: choose its Item" }],
	});
	const html = guided.requestHtml(request({ next: wait }), null, null);
	assert.ok(!html.includes("cb-btn primary"), "nothing is this person's turn");
	assert.match(html, /<button type="button" class="cb-btn" data-rq="item">We sell it already: choose its Item<\/button>/);
	assert.ok(html.indexOf("Who has it now") < html.indexOf("We sell it already"), "who has it comes first");
	assert.equal(html.split("cb-item-pick").length, 2, "one box to choose in");
	const bare = guided.requestHtml(request({ next: next({ state: "waiting", mine: false, action: null, also: [] }) }), null, null);
	assert.ok(!bare.includes("cb-item-pick"));
});

test("with an action the light ones stand beside it, before what it does", () => {
	const html = guided.requestHtml(
		request({ next: next({ also: [{ kind: "press", method: "cetech_commerce_bridge.new_products.another_product", label: "It is another product" }] }) }),
		null,
		null
	);
	assert.equal(html.split("cb-btn primary").length, 2, "one highlighted button");
	assert.match(html, /data-method="cetech_commerce_bridge\.new_products\.another_product">It is another product<\/button><\/div><p class="cb-muted cb-does">/);
});

// A form of ERPNext's as far as the banner needs it, and what the server was asked about it.
function banners() {
	const asked = [];
	const line = { removed: 0 };
	const scope = {
		$: (html) => ({ html: html, on() {} }),
		frappe: { call: (options) => asked.push(options) },
	};
	const open = (doctype, doc) => {
		const at = { length: 1, prepend() {} };
		const frm = {
			doctype: doctype,
			doc: doc,
			is_new: () => Boolean(doc.__islocal),
			$wrapper: { find: (css) => (css === ".cb-guide" ? { remove: () => (line.removed += 1) } : { first: () => at }) },
		};
		form.mount(frm, scope);
		return frm;
	};
	return { asked: asked, line: line, open: open, scope: scope };
}

test("a payment is asked about only where it is one with a supplier", () => {
	const { asked, line, open, scope } = banners();
	const frm = open("Payment Entry", { name: "PAY-1", party_type: "Supplier" });
	assert.deepEqual(asked[0].args, { doctype: "Payment Entry", name: "PAY-1" });
	// The same form, now with a customer's payment: the line of the one before goes, and none is asked for.
	const before = line.removed;
	frm.doc = { name: "PAY-2", party_type: "Customer" };
	form.mount(frm, scope);
	assert.equal(asked.length, 1);
	assert.equal(line.removed, before + 1);
	// An answer that comes late for the payment before draws nothing over this one.
	const drawn = [];
	scope.$ = (html) => drawn.push(html);
	asked[0].callback({ message: { task: { title: "Late" } } });
	assert.deepEqual(drawn, []);
});

test("a bill that nobody saved yet is described by its supplier, its delivery and the bill it is against", () => {
	const { asked, open } = banners();
	open("Purchase Invoice", {
		__islocal: 1,
		company: "Example Trading",
		supplier: "Kojo",
		is_return: 1,
		return_against: "BILL-1",
		items: [{ item_code: "HAMMER", purchase_receipt: "PR-2", qty: -2 }],
	});
	const args = asked[0].args;
	assert.deepEqual([args.kind, args.party, args.against, args.company], ["Return", "Kojo", "BILL-1", "Example Trading"]);
	assert.equal(JSON.parse(args.items)[0].purchase_receipt, "PR-2");
	open("Payment Entry", {
		__islocal: 1,
		company: "Example Trading",
		payment_type: "Receive",
		party_type: "Supplier",
		party: "Kojo",
		references: [{ reference_doctype: "Purchase Invoice", reference_name: "BILL-2" }],
	});
	assert.deepEqual([asked[1].args.kind, asked[1].args.party], ["Receive", "Kojo"]);
	assert.deepEqual(JSON.parse(asked[1].args.items), [{ reference_doctype: "Purchase Invoice", reference_name: "BILL-2" }]);
	for (const field of ["party", "against", "items", "kind"]) assert.match(python, new RegExp("def banner\\([^)]*\\b" + field + "\\b"));
});

test("what was bought without tax gets none from ERPNext's form, and everything else does", () => {
	const put = [];
	const frm = { cscript: { apply_default_taxes: () => put.push("taxes") }, doc: { __onload: { cetech_without_tax: 1 } }, is_new: () => true };
	form.withoutTax(frm);
	frm.cscript.apply_default_taxes();
	assert.deepEqual(put, []);
	frm.doc = { __onload: {} };
	frm.cscript.apply_default_taxes();
	frm.doc = {};
	frm.cscript.apply_default_taxes();
	assert.deepEqual(put, ["taxes", "taxes"]);
	// A form without ERPNext's function, as a later version may have it, is left alone.
	form.withoutTax({ cscript: {} });
	form.withoutTax({});
	const text = fs.readFileSync(path.join(APP, "guided", "market.py"), "utf8");
	assert.ok(text.includes('"cetech_without_tax"') && source.includes("cetech_without_tax"));
});

test("a way out that fills in the page it opens keeps what stands after its question mark", () => {
	const went = [];
	const scope = { frappe: { set_route: (...parts) => went.push(parts) } };
	const href = "/desk/payment-reconciliation?company=One&party=Kojo";
	form.act({}, scope, { kind: "link", href: href });
	form.act({}, scope, { kind: "link", href: "/desk/payment-reconciliation" });
	assert.deepEqual(went, [[href], ["payment-reconciliation"]]);
});

// Goods brought from another shop or store (guided/bring.py).
const BRING = "cetech_commerce_bridge.guided.bring.bring";
const PLACES = [
	{ value: "Stores - X", label: "9 at Stores" },
	{ value: "Back Room - X", label: "3 at Back <Room>" },
];

// The request's page with one press on it: what the page asked the server, and what it asked the person.
async function pressBring(places) {
	const asked = [];
	const prompts = [];
	let press = null;
	const el = { addEventListener: (_event, handler) => (press = handler), contains: () => true, querySelectorAll: () => [], scrollIntoView() {} };
	const ctx = {
		draw() {},
		frappe: { prompt: (fields, done, title, label) => prompts.push({ fields: fields, done: done, title: title, label: label }) },
		call: (method, args) => {
			asked.push([method, args]);
			return Promise.resolve(request());
		},
	};
	guided.pageHtml(["store-home", "request", "ASK-1"], request());
	guided.listen(el, ctx);
	const way = { kind: "bring", method: BRING, places: places, label: "Have them brought" };
	// The browser reads the button's data as the page wrote it.
	const html = guided.nextHtml(next({ mine: false, action: null, who: "A buyer.", also: [way] }), null);
	const written = html.match(/data-places="([^"]*)"/)[1].replaceAll("&quot;", '"').replaceAll("&lt;", "<").replaceAll("&gt;", ">").replaceAll("&amp;", "&");
	const button = { dataset: { rq: "bring", method: BRING, places: written } };
	const event = { target: { closest: () => button }, stopPropagation() {}, preventDefault() {} };
	press(event);
	return { asked: asked, prompts: prompts };
}

test("one store holds the goods: one press has them brought from it", async () => {
	const { asked, prompts } = await pressBring(PLACES.slice(0, 1));
	assert.equal(prompts.length, 0);
	assert.deepEqual(asked, [[BRING, { name: "ASK-1", place: "Stores - X" }]]);
});

test("several stores hold them: the person says from which, the fullest is filled in", async () => {
	const { asked, prompts } = await pressBring(PLACES);
	assert.equal(asked.length, 0);
	const [field] = prompts[0].fields;
	assert.deepEqual([field.fieldtype, field.default, field.options], ["Select", "Stores - X", PLACES]);
	prompts[0].done({ place: "Back Room - X" });
	assert.deepEqual(asked, [[BRING, { name: "ASK-1", place: "Back Room - X" }]]);
});

test("a press on a form about the customer's request leads to that request's page", () => {
	const calls = [];
	const scope = { frappe: { call: (options) => calls.push(options), set_route: (...parts) => calls.push(parts) } };
	form.act({ doc: { name: "MAT-STE-1" } }, scope, { kind: "press", method: "cetech_commerce_bridge.guided.bring.buy_instead", request: "ASK-1" });
	assert.deepEqual([calls[0].method, calls[0].args], ["cetech_commerce_bridge.guided.bring.buy_instead", { name: "ASK-1" }]);
	calls[0].callback();
	assert.deepEqual(calls[1], ["store-home", "request", "ASK-1"]);
});

// Goods that orders wait for (guided/for_orders.py).
test("a form whose goods are for orders names them, each with the page this person may open", () => {
	const html = form.bannerHtml(
		banner({}, {
			heading: "For orders that wait.",
			about: "Order 56 waits for 5 × <Pump>.",
			requests: [
				{ go: "order/shop-o-56", form: null, title: "Order 56", status: "Waits for its goods" },
				{ go: null, form: "SAL-ORD-1", title: "Order 57", status: "Taken back" },
				{ go: null, form: null, title: "Order 58", status: "Its goods are there" },
			],
		})
	);
	assert.match(html, /<strong>For orders that wait\.<\/strong> Order 56 waits for 5 × &lt;Pump&gt;\./);
	assert.match(html, /data-go="order\/shop-o-56">Order 56/);
	assert.match(html, /href="\/desk\/sales-order\/SAL-ORD-1">Order 57/);
	assert.match(html, /<li>Order 58 /);
});

test("a press that changes the draft shows it again, and goes to the first page where nothing is left of it", () => {
	const calls = [];
	const scope = {
		frappe: { call: (options) => calls.push(options), set_route: (...parts) => calls.push(parts), model: { clear_doc: (...parts) => calls.push(parts) } },
	};
	const frm = { doctype: "Material Request", doc: { name: "MAT-MR-1" }, reload_doc: () => calls.push("again") };
	form.act(frm, scope, { kind: "call", method: "cetech_commerce_bridge.guided.for_orders.take_off", args: { name: "MAT-MR-1" } });
	assert.deepEqual(calls[0].args, { name: "MAT-MR-1" });
	calls[0].callback({ message: { kept: true } });
	// ERPNext's own Stop and Re-open answer nothing.
	calls[0].callback({});
	calls[0].callback({ message: { kept: false } });
	assert.deepEqual(calls.slice(1), ["again", "again", ["Material Request", "MAT-MR-1"], ["store-home"]]);
});

test("a request begun and left before saving is named under the press that starts a new one", () => {
	globalThis.locals = {
		"Bridge Customer Request": {
			"new-1": { name: "new-1", __islocal: 1, customer_name: "Ama <Mensah>", asked_for: "Bamboo tongue scraper" },
			"new-2": { name: "new-2", __islocal: 1, buying_as: "For themselves" },
			"ASK-9": { name: "ASK-9", customer_name: "Saved already" },
		},
	};
	try {
		const html = guided.startHtml();
		assert.match(html, /Not saved yet: what Ama &lt;Mensah&gt; asked for/);
		assert.match(html, /You began to write it\. Go on with it, and save\. · Bamboo tongue scraper/);
		assert.match(html, /data-rq="open" data-doctype="Bridge Customer Request" data-name="new-1"/);
		assert.match(html, /data-rq="throw" data-name="new-1">Throw it away/);
		assert.ok(!/new-2|Saved already/.test(html));
	} finally {
		delete globalThis.locals;
	}
	assert.ok(!/Not saved yet/.test(guided.startHtml()));
});
