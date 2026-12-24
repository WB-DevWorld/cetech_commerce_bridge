const test = require("node:test");
const assert = require("node:assert/strict");
const path = require("node:path");

let events;
let calls;
let messages;
global.__ = (text, values) => (values || []).reduce((all, value, i) => all.replace(`{${i}}`, value), text);
global.frappe = {
	ui: { form: { on: (_doctype, given) => (events = given) } },
	user: { has_role: (role) => role === frappe.role },
	utils: {
		escape_html: (text) => String(text).replace(/&/g, "&amp;").replace(/</g, "&lt;"),
		get_form_link: (doctype, name) => `/desk/${doctype}/${encodeURIComponent(name)}`,
	},
	confirm: (_text, yes) => yes(),
	msgprint: (message) => messages.push(message),
	call: (options) => {
		calls.push(options);
		options.callback({ message: frappe.answer });
	},
};
require(path.resolve(
	__dirname,
	"../../commerce_bridge/doctype/bridge_picture_copy/bridge_picture_copy.js"
));

function form(state, role = "PIM Manager") {
	calls = [];
	messages = [];
	frappe.role = role;
	const buttons = {};
	events.refresh({
		doc: { name: "copy1", state },
		add_custom_button: (label, action) => (buttons[label] = action),
		set_intro() {},
		reload_doc() {},
	});
	return buttons;
}

test("Only a manager gets the buttons, and one taken down has the way back instead of Delete now", () => {
	assert.deepEqual(Object.keys(form("Ready", "PIM Viewer")), []);
	assert.deepEqual(Object.keys(form("Ready")), ["Take down now", "Delete now"]);
	assert.deepEqual(Object.keys(form("Failed")), ["Take down now", "Delete now", "Try again"]);
	assert.deepEqual(Object.keys(form("Taken Down")), ["Delete its files again", "Allow it again"]);
});

test("Take down now says what is left to repair, and names nothing that is not there", () => {
	frappe.answer = {
		files: 4,
		problem: null,
		products: [{ name: "P-1", title: "Pump <b>" }],
		items: [],
		shops: ["medusa_cb"],
		addresses: ["https://media.example.com/p1/a/pump-400.webp"],
		still_open: [],
	};
	form("Ready")["Take down now"]();
	assert.match(calls[0].method, /take_down\.take_down$/);
	const { message, indicator } = messages[0];
	assert.equal(indicator, "orange");
	assert.match(message, /Pump &lt;b>/);
	assert.match(message, /medusa_cb/);
	assert.match(message, /pump-400\.webp/);
	assert.doesNotMatch(message, /Items another picture|outside the picture store/);
});

test("A store that did not answer is said first", () => {
	frappe.answer = { files: 0, problem: "Busy.", products: [], items: [], shops: [], addresses: [], still_open: [] };
	form("Ready")["Take down now"]();
	assert.equal(messages[0].indicator, "red");
	assert.match(messages[0].message, /not deleted yet.*Busy\./s);
});
