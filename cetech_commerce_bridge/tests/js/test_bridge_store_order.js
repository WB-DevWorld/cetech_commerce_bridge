const test = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");

global.frappe = { ui: { form: { on() {} } } };

const DOCTYPE_DIR = path.resolve(__dirname, "..", "..", "commerce_bridge", "doctype", "bridge_store_order");
const page = require(path.join(DOCTYPE_DIR, "bridge_store_order.js"));
const meta = JSON.parse(fs.readFileSync(path.join(DOCTYPE_DIR, "bridge_store_order.json"), "utf8"));
const states = meta.fields.find((field) => field.fieldname === "intake_state").options.split("\n");

test("every state has a line and a colour", () => {
	for (const state of states) {
		assert.ok(page.TEXT[state], state);
		assert.ok(page.COLOUR[state], state);
	}
});

test("an order whose payment needs checking says so, and offers the button to a Sales Manager only", () => {
	const doc = { intake_state: "Needs a Person", payment_problem: 1 };
	const view = page.describe(doc, true);
	assert.match(view.text, /Paystack/);
	assert.deepEqual(view.buttons, ["accept_payment", "deal_with"]);
	assert.deepEqual(page.describe(doc, false).buttons, []);
});

test("an order a person dealt with by hand asks for no payment check, whatever its payment still shows", () => {
	const doc = { intake_state: "Dealt With by Hand", payment_problem: 1, sales_order: "SO-1" };
	const view = page.describe(doc, true);
	assert.ok(!view.buttons.includes("accept_payment"), JSON.stringify(view.buttons));
	assert.doesNotMatch(view.text, /The payment is right/);
});

test("Paystack can be asked again by a Sales Manager, where the store's check is on", () => {
	const doc = { intake_state: "Needs a Person", payment_problem: 1, __onload: { may_ask_paystack: true } };
	assert.deepEqual(page.describe(doc, true).buttons, ["accept_payment", "ask_paystack", "deal_with"]);
	assert.deepEqual(page.describe(doc, false).buttons, []);
});

test("an order with nothing to check about its payment offers no payment button", () => {
	assert.deepEqual(page.describe({ intake_state: "Needs a Person", payment_problem: 0 }, true).buttons, [
		"make",
		"deal_with",
	]);
	assert.deepEqual(page.describe({ intake_state: "Made" }, true).buttons, []);
});

test("an order that waits for a person offers Dealt With by Hand to a Sales Manager only", () => {
	const doc = { intake_state: "Needs a Person", payment_problem: 0 };
	assert.match(page.describe(doc, true).text, /Dealt With by Hand/);
	assert.deepEqual(page.describe(doc, false).buttons, []);
	for (const state of ["Waiting", "Made", "Dealt With by Hand", "Not for ERPNext"]) {
		assert.ok(!page.describe({ intake_state: state }, true).buttons.includes("deal_with"), state);
	}
});

test("its draft can be made from its page only when none exists and no payment waits to be checked", () => {
	assert.ok(page.describe({ intake_state: "Waiting" }, true).buttons.includes("make"));
	assert.match(page.describe({ intake_state: "Needs a Person" }, true).text, /Make its draft Sales Order/);
	for (const doc of [
		{ intake_state: "Waiting" },
		{ intake_state: "Needs a Person", sales_order: "SO-1" },
		{ intake_state: "Needs a Person", payment_problem: 1 },
		{ intake_state: "Made", sales_order: "SO-1" },
		{ intake_state: "Dealt With by Hand" },
		{ intake_state: "Not for ERPNext" },
	]) {
		const offered = page.describe(doc, true).buttons.includes("make");
		const expected = doc.intake_state === "Waiting" && !doc.sales_order;
		assert.equal(offered, expected, JSON.stringify(doc));
	}
	assert.ok(!page.describe({ intake_state: "Waiting" }, false).buttons.includes("make"));
});

test("Make its draft Delivery Note is offered only where the Delivery Engine's details are kept, to a Sales Manager", () => {
	// The server says with the page that this login may make Delivery Notes (a draft Sales Order: 0).
	const mayMake = { sales_order_docstatus: 0, may_make_delivery_note: true };
	const made = { intake_state: "Made", sales_order: "SO-1", de_record: "Read, version 2", __onload: mayMake };
	assert.ok(page.describe(made, true).buttons.includes("delivery_note"));
	assert.match(page.describe(made, true).text, /Make its draft Delivery Note/);
	assert.ok(!page.describe(made, false).buttons.includes("delivery_note"));
	for (const doc of [
		{ intake_state: "Made", sales_order: "SO-1" },
		{ intake_state: "Waiting", de_record: "Read" },
		{ intake_state: "Needs a Person", sales_order: "SO-1", de_record: "Read" },
		{ intake_state: "Not for ERPNext", de_record: "None for this order" },
	]) {
		assert.ok(!page.describe(doc, true).buttons.includes("delivery_note"), JSON.stringify(doc));
	}
	// An order dealt with by hand: see "a dealt-with order ..." below.
	// Once a draft is made, the line stops repeating itself; the button stays for a second delivery.
	const noted = { ...made, delivery_note: "DN-1" };
	assert.doesNotMatch(page.describe(noted, true).text, /Make its draft Delivery Note/);
	assert.ok(page.describe(noted, true).buttons.includes("delivery_note"));
});

test("the Delivery Note button calls the store app's own method and says what was made", () => {
	assert.equal(page.DELIVERY_NOTE, "cetech_commerce_bridge.woocommerce.delivery.make_delivery_note");
	assert.equal(
		page.deliveryNoteMessage({ name: "MAT-DN-0001", made: true }),
		"Draft Delivery Note MAT-DN-0001 made. Check it and submit it. The delivery details are in its Instructions box, under More Info, Additional Info."
	);
	assert.match(page.deliveryNoteMessage({ name: "MAT-DN-0001", made: false }), /already made for this order/);
	// ERPNext keeps the Instructions box in a folded section: both notes say where it is.
	assert.match(page.deliveryNoteMessage({ name: "MAT-DN-0001", made: false }), /under More Info, Additional Info\.$/);
});

// The re-run of 4 Dec 2026: what comes next once the Sales Order is submitted, for each reader.
const SUBMITTED = { intake_state: "Made", sales_order: "SO-1", de_record: "Read, version 2" };
function loaded(values) {
	return {
		...SUBMITTED,
		__onload: { sales_order_docstatus: 1, sales_order_status: "To Deliver and Bill", may_make_delivery_note: true, ...values },
	};
}

test("D.17: a Sales User with a draft Delivery Note is told to check and submit it, and where it is", () => {
	const doc = { ...loaded({ delivery_note_docstatus: 0, may_submit_delivery_note: true }), delivery_note: "DN-1" };
	const view = page.describe(doc, READER);
	assert.equal(
		view.text,
		"Its Sales Order is submitted, with the store's total. Its draft Delivery Note is made, with the delivery details in its Instructions box (under More Info, Additional Info). Open it from Delivery Note below, check it and submit it."
	);
	assert.deepEqual(view.buttons, []);
	// A login that may not submit Delivery Notes (a Sales Manager alone, a PIM Manager) is told who does.
	const other = page.describe({ ...doc, __onload: { ...doc.__onload, may_submit_delivery_note: false } }, SALES_MANAGER);
	assert.match(other.text, /Someone with ERPNext's Sales User or Stock User role checks it and submits it\.$/);
});

test("D.25: once all of it is delivered, the line says so and no Delivery Note is offered", () => {
	const doc = { ...loaded({ sales_order_delivered: 100, sales_order_status: "To Bill", delivery_note_docstatus: 1 }), delivery_note: "DN-1" };
	for (const reader of [SYSTEM_MANAGER, SALES_MANAGER, READER]) {
		const view = page.describe(doc, reader);
		assert.equal(view.text, "Its Sales Order is submitted, with the store's total. All of it is delivered. Nothing more needs doing here.");
		assert.ok(!view.buttons.includes("delivery_note"), JSON.stringify(reader));
	}
	// A dealt-with order delivered in full is not offered one either.
	const dealt = { ...doc, intake_state: "Dealt With by Hand" };
	assert.ok(!page.describe(dealt, SALES_MANAGER).buttons.includes("delivery_note"));
});

test("a dealt-with order whose Sales Order is submitted still gets its Delivery Note here; a cancelled or missing one does not", () => {
	// Staff mark an order Dealt With by Hand after putting its Sales Order right themselves; only this
	// page's button brings the Delivery Engine's details into the Delivery Note (the session, 5 Dec 2026).
	const NOTHING_MORE = "A person has dealt with this order. What Was Done says how. Nothing more is made from it.";
	const submitted = { ...loaded({}), intake_state: "Dealt With by Hand" };
	const may = page.describe(submitted, SALES_MANAGER);
	assert.ok(may.buttons.includes("delivery_note"));
	assert.equal(
		may.text,
		"A person has dealt with this order. What Was Done says how. Its Sales Order is submitted. Press Make its draft Delivery Note to make the Delivery Note with the delivery details in its Instructions. A person checks it and submits it."
	);
	assert.doesNotMatch(may.text, /Nothing more is made/);
	// A login that may not make Delivery Notes is told whom to ask; a reader, who does it.
	const mayNot = page.describe({ ...loaded({ may_make_delivery_note: false }), intake_state: "Dealt With by Hand" }, SALES_MANAGER);
	assert.ok(!mayNot.buttons.includes("delivery_note"));
	assert.match(mayNot.text, /Its Sales Order is submitted\. Ask someone with the Sales User or Stock User role to make its Delivery Note: your login may not make Delivery Notes in ERPNext\.$/);
	const reader = page.describe(submitted, READER);
	assert.deepEqual(reader.buttons, []);
	assert.match(reader.text, /Its Sales Order is submitted\. A Sales Manager whose login also has the Sales User or Stock User role makes its draft Delivery Note here/);
	// Its Sales Order cancelled (order 8105), gone, or never made (order 8403): nothing more is made from it.
	for (const doc of [
		{ ...loaded({ sales_order_docstatus: 2, sales_order_status: "Cancelled" }), intake_state: "Dealt With by Hand" },
		{ ...SUBMITTED, intake_state: "Dealt With by Hand", __onload: { may_make_delivery_note: true } },
		{ intake_state: "Dealt With by Hand", de_record: "Read, version 2", __onload: { may_make_delivery_note: true } },
	]) {
		for (const who of [SYSTEM_MANAGER, SALES_MANAGER, READER]) {
			const view = page.describe(doc, who);
			assert.ok(!view.buttons.includes("delivery_note"), JSON.stringify(doc));
			assert.equal(view.text, NOTHING_MORE, JSON.stringify(doc));
		}
	}
});

test("a cancelled Sales Order offers no Delivery Note: it cannot be submitted again", () => {
	// The check of 0.13.1 on screen, order 8105: the button was there, and its answer said to submit
	// the cancelled Sales Order.
	const doc = loaded({ sales_order_docstatus: 2, sales_order_status: "Cancelled" });
	for (const reader of [SYSTEM_MANAGER, SALES_MANAGER, READER]) {
		const view = page.describe(doc, reader);
		assert.ok(!view.buttons.includes("delivery_note"), JSON.stringify(reader));
		assert.equal(view.text, "Its Sales Order was cancelled in ERPNext. If the order is still a sale, make its Sales Order by hand.");
		assert.doesNotMatch(view.text, /submit/);
	}
});

test("part delivered: the rest is offered, in words for the reader", () => {
	const doc = { ...loaded({ sales_order_delivered: 40, delivery_note_docstatus: 1 }), delivery_note: "DN-1" };
	assert.match(page.describe(doc, SALES_MANAGER).text, /Part of it is delivered\. Press Make its draft Delivery Note for the rest\.$/);
	assert.ok(page.describe(doc, SALES_MANAGER).buttons.includes("delivery_note"));
	// The button needs ERPNext's Sales User or Stock User role too: a Sales Manager alone may not make
	// a Delivery Note (the check of 0.13.1 on screen).
	assert.match(
		page.describe(doc, READER).text,
		/Part of it is delivered\. A Sales Manager whose login also has the Sales User or Stock User role makes a draft Delivery Note for the rest here\.$/
	);
});

test("on hold or closed: who may resume or re-open it is told how, anyone else who does it", () => {
	for (const [status, own, other] of [
		["On Hold", /open the Sales Order and choose Status, Resume\./, /someone with the Sales User or Sales Manager role resumes it/],
		["Closed", /open the Sales Order and choose Status, Re-open\./, /someone with the Sales User or Sales Manager role re-opens it/],
	]) {
		const mine = loaded({ sales_order_status: status, may_change_sales_order_status: true });
		assert.match(page.describe(mine, SALES_MANAGER).text, own);
		assert.match(page.describe(mine, SALES_MANAGER).text, /Then press Make its draft Delivery Note\.$/);
		// The button stays: pressed, it says the same.
		assert.ok(page.describe(mine, SALES_MANAGER).buttons.includes("delivery_note"));
		const theirs = loaded({ sales_order_status: status, may_change_sales_order_status: false });
		assert.match(page.describe(theirs, SYSTEM_MANAGER).text, other);
		assert.doesNotMatch(page.describe(theirs, READER).text, /\bpress\b/i);
	}
});

test("a Sales Manager or System Manager who may not make Delivery Notes is not told to press for one, nor offered it", () => {
	// The review of 0.13.1: such a login (a Sales Manager alone, a System Manager without the Sales
	// User or Stock User role) was told to press Make its draft Delivery Note, and ERPNext refused it.
	const ask = /Ask someone with the Sales User or Stock User role to make its Delivery Note: your login may not make Delivery Notes in ERPNext\.$/;
	for (const seller of [SALES_MANAGER, SYSTEM_MANAGER]) {
		const say = (doc) => page.describe(doc, seller);
		const views = {
			draft: say({ ...SUBMITTED, __onload: { sales_order_docstatus: 0, may_make_delivery_note: false } }),
			submitted: say(loaded({ may_make_delivery_note: false })),
			part: say({ ...loaded({ sales_order_delivered: 40, delivery_note_docstatus: 1, may_make_delivery_note: false }), delivery_note: "DN-1" }),
			on_hold: say(loaded({ sales_order_status: "On Hold", may_change_sales_order_status: true, may_make_delivery_note: false })),
			closed: say(loaded({ sales_order_status: "Closed", may_change_sales_order_status: false, may_make_delivery_note: false })),
			dealt: say({ ...loaded({ may_make_delivery_note: false }), intake_state: "Dealt With by Hand" }),
		};
		for (const [name, view] of Object.entries(views)) {
			assert.ok(!view.buttons.includes("delivery_note"), `${name}: ${JSON.stringify(seller)}`);
			assert.doesNotMatch(view.text, /Make its draft Delivery Note/, name);
			assert.doesNotMatch(view.text, /\bpress\b/i, name);
		}
		assert.match(views.draft.text, /Once its Sales Order is submitted, ask someone with the Sales User or Stock User role to make its Delivery Note: your login may not make Delivery Notes in ERPNext\.$/);
		assert.match(views.submitted.text, ask);
		assert.equal(views.submitted.text, "Its Sales Order is submitted, with the store's total. " + page.NEXT.ask);
		assert.match(views.part.text, /Part of it is delivered\. Ask someone with the Sales User or Stock User role to make a Delivery Note for the rest: your login may not make Delivery Notes in ERPNext\.$/);
		assert.match(views.on_hold.text, /open the Sales Order and choose Status, Resume\. Then ask someone with the Sales User or Stock User role to make its Delivery Note/);
		assert.match(views.closed.text, /someone with the Sales User or Sales Manager role re-opens it .*\. Then ask someone with the Sales User or Stock User role to make its Delivery Note/);
	}
	// One who may is offered the button and told to press it, as before.
	const may = page.describe(loaded({}), SALES_MANAGER);
	assert.ok(may.buttons.includes("delivery_note"));
	assert.match(may.text, /Press Make its draft Delivery Note/);
	// A Sales User or PIM Manager reads who does it, whatever their right: the button is a Sales Manager's.
	const reader = page.describe(loaded({ may_make_delivery_note: true }), READER);
	assert.deepEqual(reader.buttons, []);
	assert.match(reader.text, /A Sales Manager whose login also has the Sales User or Stock User role makes its draft Delivery Note here/);
});

test("an order the Delivery Engine did not handle says how its Delivery Note is made", () => {
	const doc = { intake_state: "Made", sales_order: "SO-1", __onload: { sales_order_docstatus: 1, may_submit_delivery_note: true } };
	assert.match(page.describe(doc, READER).text, /Make its Delivery Note from the Sales Order, as usual: on the Sales Order, Create, Delivery Note\.$/);
	const other = { ...doc, __onload: { sales_order_docstatus: 1 } };
	assert.match(page.describe(other, READER).text, /Someone with ERPNext's Sales User or Stock User role makes its Delivery Note/);
	assert.deepEqual(page.describe(doc, SALES_MANAGER).buttons, []);
});

test("M.20: an order that waits for a person with its draft Sales Order kept says to check and submit it", () => {
	const doc = { intake_state: "Needs a Person", sales_order: "SO-1", __onload: { sales_order_docstatus: 0 } };
	const view = page.describe(doc, SALES_MANAGER);
	assert.match(view.text, /Its draft Sales Order is kept: check it as What Needs a Person says, then submit it/);
	assert.match(view.text, /press Dealt With by Hand and say what you did\.$/);
	// A submitted one (D.21: cancelled at the store) keeps the general line.
	const submitted = { ...doc, __onload: { sales_order_docstatus: 1 } };
	assert.doesNotMatch(page.describe(submitted, SALES_MANAGER).text, /draft Sales Order is kept/);
});

const KEPT_PRICES = "Its lines keep the prices the store accepted: Ignore Pricing Rule is ticked on it (section Currency and Price List), so ERPNext's Pricing Rules do not change them.";

test("the help under the Sales Order box follows the Sales Order", () => {
	const draft = { intake_state: "Made", sales_order: "SO-1", __onload: { sales_order_docstatus: 0 } };
	// It says why Ignore Pricing Rule is ticked (the re-run of 4 Dec 2026, Q.10).
	const kept = " " + KEPT_PRICES;
	assert.equal(page.describe(draft, true).salesOrderHelp, "Made by the store app as a draft. A person checks it and submits it." + kept);
	assert.equal(
		page.describe({ ...draft, __onload: { sales_order_docstatus: 1 } }, true).salesOrderHelp,
		"Made by the store app as a draft, and since submitted by a person." + kept
	);
	assert.match(page.describe({ ...draft, __onload: { sales_order_docstatus: 2 } }, true).salesOrderHelp, /cancelled in ERPNext/);
	assert.equal(page.describe({ intake_state: "Waiting" }, true).salesOrderHelp, "");
	const help = meta.fields.find((field) => field.fieldname === "sales_order").description;
	assert.equal(help, page.SALES_ORDER_HELP[0]);
});

test("the delivery fields are on the page, read only", () => {
	for (const name of [
		"de_record",
		"de_fulfilment",
		"de_delivery_option",
		"de_estimate",
		"de_charge",
		"de_area",
		"de_zone",
		"de_cash_on_delivery",
		"de_pickup_location",
		"de_shipment",
		"delivery_note",
		"store_told_change",
	]) {
		const field = meta.fields.find((row) => row.fieldname === name);
		assert.ok(field, name);
		assert.equal(field.read_only, 1, name);
	}
});

// Frappe shows a box when its depends_on, read as JavaScript about the record, is true.
function shown(fieldname, doc) {
	const rule = meta.fields.find((field) => field.fieldname === fieldname).depends_on || "";
	return rule ? Boolean(new Function("doc", `return (${rule.replace(/^eval:/, "")});`)(doc)) : true;
}

test("an order the Delivery Engine did not handle shows no Delivery Engine section", () => {
	// Check of 30 Nov 2026, wording 12: "Delivery Charge Quoted 0" was shown under it.
	const none = { de_record: "None for this order", de_charge: 0, de_cash_on_delivery: 1 };
	assert.equal(shown("delivery_engine_section", none), false);
	assert.equal(shown("delivery_engine_section", {}), false);
	for (const handled of [
		{ de_record: "Read, version 2", de_fulfilment: "Delivery", de_charge: 30 },
		{ de_record: "Read", de_fulfilment: "Pickup", de_pickup_location: "Ring Road Shop" },
		{ de_record: "Read", de_zone: "4" },
	]) {
		assert.equal(shown("delivery_engine_section", handled), true, JSON.stringify(handled));
	}
});

test("a submitted Sales Order is not called a draft", () => {
	// Check of 30 Nov 2026, wording 10.
	const label = meta.fields.find((field) => field.fieldname === "sales_order").label;
	assert.equal(label, "Sales Order");
	assert.doesNotMatch(meta.fields.find((field) => field.fieldname === "delivery_note").label, /Draft/);
	const draft = { intake_state: "Made", sales_order: "SO-1", __onload: { sales_order_docstatus: 0 } };
	assert.match(page.describe(draft, true).text, /A draft Sales Order exists/);
	const submitted = { ...draft, de_record: "Read", __onload: { sales_order_docstatus: 1, may_make_delivery_note: true } };
	const view = page.describe(submitted, true);
	assert.doesNotMatch(view.text, /draft Sales Order/);
	assert.match(view.text, /Its Sales Order is submitted/);
	assert.match(view.text, /^Its Sales Order is submitted, with the store's total\. Press Make its draft Delivery Note/);
	assert.ok(view.buttons.includes("delivery_note"));
	const cancelled = { ...draft, __onload: { sales_order_docstatus: 2 } };
	assert.match(page.describe(cancelled, true).text, /was cancelled in ERPNext/);
});

test("the send-list change's help does not send Sales staff to a page they may not open", () => {
	// Check of 30 Nov 2026, wording 6.
	const help = meta.fields.find((field) => field.fieldname === "store_told_change").description;
	assert.doesNotMatch(help, /Open it to see/);
	assert.match(help, /Only a PIM Manager or a System Manager can open it/);
});

// The staff guide's walk of 30 Nov 2026: a Sales Manager was told about Make draft Sales Orders on
// the Store Connection, which they may not open; a Sales User and a PIM Manager about buttons they
// do not have. The line names only the reader's own buttons, and otherwise says who does it.
const SYSTEM_MANAGER = { sell: true, connection: true };
const SALES_MANAGER = { sell: true, connection: false };
const READER = { sell: false, connection: false };
const BUTTONS = ["Make its draft Sales Order", "Make draft Sales Orders", "The payment is right", "Dealt With by Hand", "Make its draft Delivery Note"];

const ORDERS = [
	{ intake_state: "Waiting" },
	{ intake_state: "Needs a Person" },
	{ intake_state: "Needs a Person", payment_problem: 1 },
	{ intake_state: "Made", sales_order: "SO-1", de_record: "Read" },
	{ intake_state: "Made", sales_order: "SO-1", de_record: "Read", __onload: { sales_order_docstatus: 1 } },
];

test("a Sales Manager is not sent to the Store Connection", () => {
	for (const doc of ORDERS) {
		const view = page.describe(doc, SALES_MANAGER);
		assert.doesNotMatch(view.text, /Store Connection|Make draft Sales Orders/, JSON.stringify(doc));
	}
	assert.match(page.describe({ intake_state: "Waiting" }, SALES_MANAGER).text, /press Make its draft Sales Order\.$/);
	assert.match(page.describe({ intake_state: "Waiting" }, SYSTEM_MANAGER).text, /Make draft Sales Orders on the Store Connection/);
	const payment = page.describe({ intake_state: "Needs a Person", payment_problem: 1 }, SALES_MANAGER).text;
	assert.match(payment, /press The payment is right/);
	assert.match(payment, /Then press Make its draft Sales Order\./);
});

test("someone without the buttons is told who does it, and no button is named", () => {
	for (const doc of ORDERS) {
		const view = page.describe(doc, READER);
		assert.deepEqual(view.buttons, [], JSON.stringify(doc));
		assert.doesNotMatch(view.text, /\bpress\b/i, JSON.stringify(doc));
		for (const button of BUTTONS) {
			assert.ok(!view.text.includes(button), `${button} in: ${view.text}`);
		}
	}
	assert.match(page.describe({ intake_state: "Waiting" }, READER).text, /a Sales Manager makes its draft Sales Order/);
	assert.match(page.describe({ intake_state: "Needs a Person" }, READER).text, /A Sales Manager puts it right/);
	assert.match(page.describe({ intake_state: "Needs a Person", payment_problem: 1 }, READER).text, /A Sales Manager checks its payment/);
	assert.match(
		page.describe(ORDERS[3], READER).text,
		/a Sales Manager whose login also has the Sales User or Stock User role makes its draft Delivery Note here/
	);
});

test("the page asks who may open the Store Connection", () => {
	const intros = [];
	global.__ = (text) => text;
	global.frappe = {
		ui: { form: { on() {} } },
		session: { user: "sales@example.com" },
		user: { has_role: (role) => role === "Sales Manager" },
	};
	page.mount({ doc: { intake_state: "Waiting" }, set_intro: (text) => intros.push(text), add_custom_button() {} });
	assert.doesNotMatch(intros[0], /Store Connection/);
	global.frappe.user.has_role = (role) => role === "System Manager";
	page.mount({ doc: { intake_state: "Waiting" }, set_intro: (text) => intros.push(text), add_custom_button() {} });
	assert.match(intros[1], /Store Connection/);
	global.frappe = { ui: { form: { on() {} } } };
});

test("Dealt With By and Payment Checked By show the person's full name the server sends", () => {
	const refreshed = [];
	const frm = {
		doc: {
			dealt_with_by: "sheets.sales@sheets.test",
			__onload: { full_names: { dealt_with_by: "Sheets Sales" } },
		},
		refresh_field: (name) => refreshed.push(name),
	};
	page.showFullNames(frm);
	assert.equal(frm.doc.dealt_with_by_full_name, "Sheets Sales");
	assert.deepEqual(refreshed, ["dealt_with_by"]);
});

test("amounts are money in the order's currency, and the store's payment code shows only without words", () => {
	const field = (name) => meta.fields.find((row) => row.fieldname === name);
	for (const name of ["total", "shipping_total", "total_tax", "discount_total", "erpnext_total", "refunded_total", "de_charge"]) {
		assert.equal(field(name).fieldtype, "Currency", name);
		assert.equal(field(name).options, "currency", name);
	}
	assert.equal(field("payment_method").depends_on, "eval:!doc.payment_method_title");
	assert.equal(meta.show_title_field_in_link, 1);
});

test("Total in the Sales Order shows only once there is a Sales Order", () => {
	// The check of 0.13.1 on screen: "Total in the Sales Order ₵ 0.00" on orders with no Sales Order (8101 before, 8403).
	const field = meta.fields.find((each) => each.fieldname === "erpnext_total");
	const shown = new Function("doc", `return (${field.depends_on.replace(/^eval:/, "")});`);
	assert.equal(Boolean(shown({ sales_order: "" })), false);
	assert.equal(Boolean(shown({})), false);
	assert.equal(Boolean(shown({ sales_order: "SAL-ORD-2026-00001" })), true);
});

test("a waiting order's line holds for cash on delivery too", () => {
	// The check of 0.13.1 on screen: "Once the store has been paid" on 8103, paid on delivery.
	for (const reader of [SYSTEM_MANAGER, SALES_MANAGER, READER]) {
		const text = page.describe({ intake_state: "Waiting", payment_method: "cod" }, reader).text;
		assert.match(text, /^No draft Sales Order yet\. Once the order is paid, or taken as cash on delivery, /, JSON.stringify(reader));
		assert.doesNotMatch(text, /has been paid/);
	}
});

test("Ready to Collect is offered only when the server says so, and its words join the line at the top", () => {
	// An order that is delivered: the server sends nothing, and the page is as it was.
	assert.deepEqual(page.collection({ intake_state: "Made" }), { text: "", offer: false, takeBack: false, question: "" });
	assert.deepEqual(page.collection({ __onload: { collection: null } }), { text: "", offer: false, takeBack: false, question: "" });
	const words = "The customer collects this order. Once it is packed and set aside, press Ready to Collect.";
	const pickUp = { intake_state: "Made", sales_order: "SO-1", __onload: { sales_order_docstatus: 1, collection: { offer: true, question: "Is it packed?", words: words } } };
	assert.deepEqual(page.collection(pickUp), { text: words, offer: true, takeBack: false, question: "Is it packed?" });
	const intros = [];
	const buttons = [];
	global.__ = (text) => text;
	global.frappe = {
		ui: { form: { on() {} } },
		session: { user: "sales@example.test" },
		user: { has_role: (role) => role === "Sales User" },
	};
	const frm = (doc) => ({ doc: doc, set_intro: (text) => intros.push(text), set_df_property() {}, add_custom_button: (label) => buttons.push(label) });
	page.mount(frm(pickUp));
	assert.ok(intros[0].endsWith(words));
	assert.ok(buttons.includes("Ready to Collect"));
	// Someone who may not press is told who does, and has no button.
	buttons.length = 0;
	const reader = { intake_state: "Made", sales_order: "SO-1", __onload: { sales_order_docstatus: 1, collection: { offer: false, words: "someone with the Sales User or the Stock User role presses Ready to Collect." } } };
	page.mount(frm(reader));
	assert.ok(!buttons.includes("Ready to Collect"));
	assert.match(intros[1], /someone with the Sales User or the Stock User role presses Ready to Collect/);
	// Every other order has the line it had, with nothing added.
	page.mount(frm({ intake_state: "Waiting" }));
	assert.equal(intros[2], page.describe({ intake_state: "Waiting" }, { sell: false, connection: false }).text);
	assert.equal(page.READY_TO_COLLECT, "cetech_commerce_bridge.collection.ready_to_collect");
	global.frappe = { ui: { form: { on() {} } } };
});

test("Not Ready After All is offered only while the server says this login may take the press back", () => {
	const waiting = "Ready to collect since 26-12-2026. When the customer comes, submit its Delivery Note: that is the hand-over.";
	const made = { intake_state: "Made", sales_order: "SO-1", __onload: { sales_order_docstatus: 1, collection: { offer: false, take_back: true, words: waiting } } };
	assert.deepEqual(page.collection(made), { text: waiting, offer: false, takeBack: true, question: "" });
	const buttons = [];
	global.__ = (text) => text;
	global.frappe = {
		ui: { form: { on() {} } },
		session: { user: "sales@example.test" },
		user: { has_role: (role) => role === "Sales User" },
	};
	const frm = (doc) => ({ doc: doc, set_intro() {}, set_df_property() {}, add_custom_button: (label) => buttons.push(label) });
	page.mount(frm(made));
	assert.ok(buttons.includes("Not Ready After All"));
	assert.ok(!buttons.includes("Ready to Collect"));
	// A reader, an order still to be made ready, and every other order: no such button.
	for (const found of [{ offer: false, take_back: false, words: waiting }, { offer: true, words: "press Ready to Collect." }, null]) {
		buttons.length = 0;
		page.mount(frm({ intake_state: "Made", sales_order: "SO-1", __onload: { sales_order_docstatus: 1, collection: found } }));
		assert.ok(!buttons.includes("Not Ready After All"));
	}
	assert.equal(page.NOT_READY_AFTER_ALL, "cetech_commerce_bridge.collection.not_ready_after_all");
	global.frappe = { ui: { form: { on() {} } } };
});

test("an order whose money nobody has confirmed offers no press, and says where to read what to do", () => {
	const doc = { intake_state: "Waiting", __onload: { waits_for_its_money: true } };
	for (const may of [true, false, SALES_MANAGER, SYSTEM_MANAGER]) {
		const view = page.describe(doc, may);
		assert.deepEqual(view.buttons, []);
		assert.match(view.text, /the shop is waiting for this order's money\. What Needs a Person says what to do\./);
	}
	// Once the shop says it is paid, the order waits for its draft as before.
	assert.ok(page.describe({ intake_state: "Waiting", __onload: { waits_for_its_money: false } }, true).buttons.includes("make"));
});
