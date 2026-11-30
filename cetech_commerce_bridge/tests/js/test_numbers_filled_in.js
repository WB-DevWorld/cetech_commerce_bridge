// The numbers in a message are filled in: no "{0}" is ever left on screen.
// Found by the staff guide's walk of 30 Nov 2026: Make draft Sales Orders answered
// "Draft Sales Orders made: {0}. Waiting for a person: {1} ...", because the connection page's
// translate() took one argument and dropped the numbers.
const test = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");

const APP_DIR = path.resolve(__dirname, "..", "..");

// A Store Connection page as Frappe draws it, with the buttons kept so a test can press them.
function connectionPage(doc, roles) {
	const buttons = {};
	const said = { msgprint: [], alerts: [] };
	const answers = {};
	global.__ = (text) => text;
	global.frappe = {
		ui: { form: { on() {} } },
		session: { user: "someone@example.com" },
		user: { has_role: (role) => roles.includes(role) },
		user_roles: roles,
		datetime: { str_to_user: (value) => `day ${value}` },
		call(options) {
			if (options.callback) {
				options.callback({ message: answers[options.method] });
			}
		},
		confirm(text, yes) {
			yes();
		},
		msgprint(message) {
			said.msgprint.push(typeof message === "string" ? message : message.message);
		},
		show_alert(message) {
			said.alerts.push(typeof message === "string" ? message : message.message);
		},
		set_route() {},
	};
	const frm = {
		doc: { name: "shop", external_instance: "shop", last_test_result: "Works", ...doc },
		fields_dict: {},
		is_new: () => false,
		set_intro() {},
		reload_doc() {},
		add_custom_button(label, action) {
			buttons[label] = action;
		},
	};
	delete require.cache[require.resolve(path.join(APP_DIR, "commerce_bridge", "doctype", "bridge_store_connection", "bridge_store_connection.js"))];
	const page = require(path.join(APP_DIR, "commerce_bridge", "doctype", "bridge_store_connection", "bridge_store_connection.js"));
	page.mount(frm);
	return { buttons, said, answers };
}

test("Make draft Sales Orders says its counts as numbers", () => {
	const page = connectionPage({ drafts_from: "2026-11-01" }, ["System Manager"]);
	page.answers["cetech_commerce_bridge.woocommerce.orders.make_sales_orders"] = {
		Made: 3,
		"Needs a Person": 1,
		Waiting: 2,
		older: 7,
	};
	page.buttons["Make draft Sales Orders"]();
	assert.equal(
		page.said.msgprint[0],
		"Draft Sales Orders made: 3. Waiting for a person: 1. Not paid yet: 2. Left as Store Orders, placed before day 2026-11-01: 7. Nothing was submitted."
	);
});

test("Send stock figures now and Send prices now say how many went on the send list", () => {
	const page = connectionPage({ send_stock: 1, send_prices: 1 }, ["System Manager"]);
	page.answers["cetech_commerce_bridge.woocommerce.stock.send_stock_now"] = { listed: 12 };
	page.answers["cetech_commerce_bridge.woocommerce.prices.send_prices_now"] = { listed: 4 };
	page.buttons["Send stock figures now"]();
	page.buttons["Send prices now"]();
	assert.equal(page.said.alerts.length, 2);
	for (const alert of page.said.alerts) {
		assert.doesNotMatch(alert, /\{\d\}/);
	}
	assert.match(page.said.alerts[0], /^12 /);
	assert.match(page.said.alerts[1], /^4 /);
});

// Every script of the app whose translate() is handed numbers fills them in.
function appScripts(dir) {
	return fs.readdirSync(dir, { withFileTypes: true }).flatMap((entry) => {
		const full = path.join(dir, entry.name);
		if (entry.isDirectory()) {
			return entry.name === "tests" || entry.name === "node_modules" ? [] : appScripts(full);
		}
		return entry.name.endsWith(".js") ? [full] : [];
	});
}

test("no script hands numbers to a translate() that would drop them", () => {
	const dropping = [];
	for (const file of appScripts(APP_DIR)) {
		const source = fs.readFileSync(file, "utf8");
		const helper = source.match(/function translate\(([^)]*)\)/);
		if (!helper) {
			continue;
		}
		const takesNumbers = helper[1].split(",").length > 1;
		// A call whose words hold {0} and which passes a list after them.
		const handsNumbers = /translate\(\s*"[^"]*\{\d\}[^"]*",\s*\[/.test(source);
		if (handsNumbers && !takesNumbers) {
			dropping.push(path.relative(APP_DIR, file));
		}
	}
	assert.deepEqual(dropping, []);
});
