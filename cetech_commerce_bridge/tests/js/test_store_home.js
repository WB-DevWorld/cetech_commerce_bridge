const test = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");

const PAGE = path.resolve(__dirname, "..", "..", "commerce_bridge", "page", "store_home");
const page = require(path.join(PAGE, "store_home.js"));
// The names of the lists stand in both files.
const python = ["simple.py", "guided/orders.py"].map((file) => fs.readFileSync(path.resolve(__dirname, "..", "..", file), "utf8")).join("\n");

const ROW = { name: "s-o-1", number: "1", customer: "<b>Ama</b>", shop: "Shop", placed: "1 Dec", total: "GHS 5.00", why: "No Item. More about it.", state: { label: "Needs help", tone: "orange" } };
const home = (more) => Object.assign({ first_name: "Ama", groups: [], shops: [], sees_orders: true, sees_products: false }, more);

test("what a customer typed is never read as markup", () => {
	const html = page.ordersHtml({ group: "", search: '"><script>', rows: [ROW] });
	assert.ok(!html.includes("<b>Ama") && !html.includes("<script>"));
	assert.ok(html.includes("&lt;b&gt;Ama"));
});

test("somebody with nothing to do is told so", () => {
	assert.match(page.homeHtml(home()), /Nothing is waiting for you/);
});

test("what somebody else does is one line with its count, not a list of work", () => {
	const html = page.homeHtml(home({ groups: [{ key: "paid", title: "Paid orders to start", count: 3, rows: [ROW], mine: false, kind: "orders" }] }));
	assert.match(html, /Waiting for a Sales Manager/);
	assert.match(html, /Nothing is waiting for you/);
	assert.ok(!html.includes("data-order"));
});

test("orders that wait for their money are one line with its count, and the line opens their list", () => {
	const html = page.homeHtml(home({ groups: [{ key: "money", title: "Orders that wait for their money", note: "Pack nothing yet.", count: 2, rows: [], mine: true, kind: "line" }] }));
	assert.match(html, /data-go="orders\/money"/);
	assert.match(html, /Pack nothing yet\./);
	assert.ok(!html.includes("Waiting for a Sales Manager"));
	assert.equal(html.split("Orders that wait for their money").length, 2);
});

test("a group shows its first orders and the way to all of them", () => {
	const group = { key: "stopped", title: "Orders that need help", count: 9, rows: [ROW], mine: true, kind: "orders" };
	const html = page.homeHtml(home({ groups: [group] }));
	assert.match(html, /data-go="orders\/stopped"/);
	assert.match(html, /No Item\./);
	assert.ok(!html.includes("More about it"));
});

test("the first button of a step is the main one and stands with the reason", () => {
	const html = page.nextHtml({ tone: "orange", title: "Check the payment", why: "Twice used", buttons: [{ label: "The payment is right" }, { label: "Dealt With by Hand" }] });
	assert.equal(html.match(/cb-btn primary/g).length, 1);
	assert.ok(html.indexOf("Twice used") < html.indexOf("The payment is right"));
	assert.match(page.askHtml("What did you check?", "Save"), /<label for="cb-note">What did you check\?/);
});

test("a press that only takes something back is not dark on the page either", () => {
	const html = page.nextHtml({ tone: "green", title: "Nothing more is sent", why: "1 x Rope came back", buttons: [{ label: "Open the Sales Order", minor: 1 }] });
	assert.ok(html.includes("Open the Sales Order"));
	assert.ok(!html.includes("cb-btn primary"));
});

test("the groups of the page are the groups the server makes, under the same names", () => {
	for (const [key, title] of Object.entries(page.GROUPS)) {
		assert.ok(python.includes(`"${key}"`) && python.includes(`_("${title}")`), key);
	}
});

test("a phone number becomes one a phone can call", () => {
	const order = { number: "1", next: { tone: "gray", title: "x", buttons: [] }, lines: [], money: [], papers: [], total: "GHS 1", customer: { phone: "024 000-0000" }, delivery: {} };
	assert.match(page.orderHtml(order), /href="tel:0240000000"/);
	const mistyped = { ...order, customer: { ...order.customer, email: null, email_mistyped: "ama.@example.com" } };
	assert.match(page.orderHtml(mistyped), /ama\.@example\.com.*This is no email address that works\. Ask the customer/);
	assert.doesNotMatch(page.orderHtml(mistyped), /mailto:/);
	const aside = page.orderHtml({ ...order, total: null, lines: [], money: [] });
	assert.match(aside, /ERPNext has the order&#39;s number only|ERPNext has the order's number only/);
	assert.doesNotMatch(aside, /0\.00|Customer and delivery/);
});

test("a parcel for somebody else than the buyer names them, and their own number where the shop has one", () => {
	const order = { number: "1", next: { tone: "gray", title: "x", buttons: [] }, lines: [], money: [], papers: [], total: "GHS 1", customer: { name: "Kojo" }, delivery: { who: "Esi", phone: "020", phone_of: null } };
	assert.match(page.orderHtml(order), /Goes to<\/dt><dd>Esi · 020</);
	order.delivery.phone_of = "Kojo";
	assert.match(page.orderHtml(order), /Goes to<\/dt><dd>Esi</);
	order.delivery = {};
	assert.doesNotMatch(page.orderHtml(order), /Goes to/);
});

test("an order at a shop whose admin is known opens there from its records", () => {
	const order = { number: "1", next: { tone: "gray", title: "x", buttons: [] }, lines: [], money: [], papers: [], total: "GHS 1", customer: {}, delivery: {}, at_the_shop: "https://shop.example.com/wp-admin/post.php?post=1&action=edit" };
	assert.doesNotMatch(page.orderHtml(order), /This order in the shop/);
	globalThis.storeGuided = { topHtml: () => "", bottomHtml: () => "" };
	try {
		assert.match(page.orderHtml(order), /data-act="shop">This order in the shop/);
		assert.doesNotMatch(page.orderHtml(Object.assign({}, order, { at_the_shop: null })), /This order in the shop/);
	} finally {
		delete globalThis.storeGuided;
	}
});

// The page on a stand-in for the browser: enough to open an order and press the buttons of its card.
function opened(next, more) {
	const heard = {};
	const asked = [];
	const pressed = [];
	const buttons = [{ disabled: false }];
	const el = {
		innerHTML: "",
		contains: () => true,
		querySelector: () => null,
		querySelectorAll: () => buttons,
		addEventListener: (type, act) => (heard[type] = heard[type] || act),
		scrollIntoView: () => {},
	};
	const order = Object.assign({ name: "s-o-7", number: "7", customer: { name: "Ama" }, delivery: {}, lines: [], money: [], papers: [], total: "GHS 5.00" }, more, {
		path: { name: "s-o-7", sales_order: "SO-7", steps: [], did: [], next: next },
	});
	const scope = {
		document: { createElement: () => el, activeElement: null },
		$: () => ({ find: () => ({ empty: () => ({ append: () => {} }) }) }),
		frappe: {
			call: (options) => {
				asked.push(options.method);
				const answer = JSON.parse(JSON.stringify(order));
				options.callback({ message: options.method.endsWith(".opened") ? { answer: answer } : answer });
			},
			set_route: () => {},
			show_alert: () => {},
			get_route: () => ["store-home", "order", "s-o-7"],
		},
	};
	const line = { act: (button, path, context) => pressed.push([button.action, path.sales_order, typeof context.reload]), queueOf: () => null, askNext: () => undefined, topHtml: () => "", bottomHtml: () => "" };
	globalThis.storeGuided = line;
	const view = page.start({}, scope);
	view.show(["store-home", "order", "s-o-7"]);
	const settle = () => new Promise((done) => setTimeout(done, 0));
	const press = (index) => heard.click({ target: { closest: () => ({ dataset: { step: String(index) } }) }, preventDefault: () => {} });
	return { asked, buttons, press, pressed, settle };
}

test("a row says what is to be collected for an order that is not paid", () => {
	const row = Object.assign({}, ROW, { collect: "not paid yet: collect GHS 5.00" });
	assert.ok(page.ordersHtml({ group: "", rows: [row] }).includes("Shop · 1 Dec · not paid yet: collect GHS 5.00"));
	assert.ok(!page.ordersHtml({ group: "", rows: [ROW] }).includes("collect"));
	const today = Object.assign({}, row, { way: "Same day <b>" });
	assert.ok(page.ordersHtml({ group: "", rows: [today] }).includes("Shop · 1 Dec · Same day &lt;b&gt; · not paid yet"));
});

test("a press that makes an ERPNext document works from the order's own page as it does over the forms", async () => {
	const it = opened({ tone: "blue", title: "Deliver it", buttons: [{ action: "make_note", label: "Make its Delivery Note", name: "SO-7" }, { action: "ready_to_collect", label: "Ready to Collect" }] });
	try {
		await it.settle();
		it.press(0);
		assert.deepEqual(it.pressed, [["make_note", "SO-7", "function"]]);
		assert.ok(it.buttons.every((button) => !button.disabled));
		// The page's own press goes to its own function, and the page is there afterwards.
		it.press(1);
		await it.settle();
		assert.ok(it.asked.includes("cetech_commerce_bridge.collection.ready_to_collect"));
		assert.equal(it.pressed.length, 1);
		assert.ok(it.buttons.every((button) => !button.disabled));
	} finally {
		delete globalThis.storeGuided;
	}
});

test("every press the server puts on an order's card is known to the page or to the order's line", () => {
	const read = (...parts) => fs.readFileSync(path.resolve(__dirname, "..", "..", ...parts), "utf8");
	const own = [...read("commerce_bridge", "page", "store_home", "store_home.js").matchAll(/^\t{4}(\w+): \[[A-Z_]+ \+ /gm)].map((found) => found[1]);
	const line = read("public", "js", "store_guided_orders.js");
	const offered = new Set();
	for (const file of fs.readdirSync(path.resolve(__dirname, "..", "..", "guided")).filter((name) => /^(orders|came_back|after_sale|invoices|shelf|courier|line_items)\.py$/.test(name))) {
		const code = read("guided", file);
		for (const found of code.matchAll(/"action": "(\w+)"|action="(\w+)"/g)) offered.add(found[1] || found[2]);
		// Names that stand in a constant: "action": NOTHING_MORE.
		for (const found of code.matchAll(/"action": ([A-Z_]+)/g)) offered.add(new RegExp("^" + found[1] + ' = "(\\w+)"', "m").exec(code)[1]);
	}
	for (const found of python.matchAll(/_button\(\s*"(\w+)"/g)) offered.add(found[1]);
	offered.add(/^ACTION = "(\w+)"/m.exec(read("woocommerce", "admin_pages.py"))[1]);
	assert.ok(offered.size > 12 && own.length > 5, [...offered].join(" "));
	for (const action of offered) {
		const known = own.includes(action) || line.includes('button.action === "' + action + '"') || new RegExp("^\\t\\t" + action + ": ", "m").test(line);
		assert.ok(known, "nobody knows the press " + action);
	}
});

test("a page that did not open says why and has one way on", () => {
	const gone = page.notOpenedHtml("gone", "order", null);
	assert.match(gone, /nothing at this address/);
	assert.match(gone, /data-go="">Go to Orders and Shops/);
	const lost = page.notOpenedHtml("", "order", null);
	assert.match(lost, /Check your connection/);
	assert.match(lost, /class="cb-btn primary" data-act="again"/);
	assert.doesNotMatch(page.notOpenedHtml("", "home", null), /data-go/);
	assert.match(page.notOpenedHtml("refused", "request", null), /Your login does not open this page/);
	// Somebody who sells orders too is not told that the page is for whoever does.
	const another = page.notOpenedHtml("another", "order", null);
	assert.match(another, /Another company sells this order/);
	assert.doesNotMatch(another, /for whoever sells/);
	assert.doesNotMatch(page.notOpenedHtml("refused", "order", { number: "<b>7", sales_order: "SO-7" }), /<b>7/);
});

test("whoever was sent the link of an order they may not read is led to its Sales Order", async () => {
	const heard = {};
	const routes = [];
	const asked = [];
	const el = { innerHTML: "", contains: () => true, querySelector: () => null, querySelectorAll: () => [], addEventListener: (type, act) => (heard[type] = heard[type] || act) };
	const frappe = {
		call: (options) => {
			asked.push([options.method, options.args]);
			options.callback({ message: { refused: true, instead: { number: "7", sales_order: "SO-7" } } });
		},
		set_route: (...route) => routes.push(route),
		get_route: () => ["store-home", "order", "s-o-7"],
	};
	const scope = { document: { createElement: () => el, activeElement: null }, $: () => ({ find: () => ({ empty: () => ({ append: () => {} }) }) }), frappe: frappe };
	page.start({}, scope).show(["store-home", "order", "s-o-7"]);
	await new Promise((done) => setTimeout(done, 0));
	assert.deepEqual(asked, [["cetech_commerce_bridge.simple.opened", { what: "order", args: '{"name":"s-o-7"}' }]]);
	assert.match(el.innerHTML, /Your part of order 7 is on its Sales Order/);
	assert.doesNotMatch(el.innerHTML, /connection/);
	heard.click({ target: { closest: () => ({ dataset: { act: "instead" } }) }, preventDefault: () => {} });
	assert.deepEqual(routes, [["Form", "Sales Order", "SO-7"]]);
});
