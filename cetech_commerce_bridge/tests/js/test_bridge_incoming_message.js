const test = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");

global.frappe = {
	ui: { form: { on() {} } },
	session: { user: "manager@example.com" },
	user: {
		roles: ["PIM Manager"],
		has_role(role) {
			return this.roles.includes(role);
		},
	},
};

const DOCTYPE_DIR = path.resolve(__dirname, "..", "..", "commerce_bridge", "doctype", "bridge_incoming_message");
const page = require(path.join(DOCTYPE_DIR, "bridge_incoming_message.js"));
const meta = JSON.parse(fs.readFileSync(path.join(DOCTYPE_DIR, "bridge_incoming_message.json"), "utf8"));
const statuses = meta.fields.find((field) => field.fieldname === "status").options.split("\n").filter(Boolean);
const inbox = fs.readFileSync(path.resolve(__dirname, "..", "..", "receiving", "__init__.py"), "utf8");

test("every status has a line and a colour", () => {
	for (const status of statuses) {
		assert.ok(page.TEXT[status], status);
		assert.ok(page.COLOUR[status], status);
	}
});

test("every reason a message waits has its own line, in the words the list uses", () => {
	const held = [...inbox.matchAll(/^HELD_\w+ = "([^"]+)"/gm)].map((match) => match[1]);
	assert.deepEqual(Object.keys(page.HELD).sort(), held.sort());
});

test("a waiting message says why it waits", () => {
	const view = page.describe({ status: "Received", held_for: "Nothing Handles This Kind Yet" }, true);
	assert.match(view.text, /not installed yet/);
	assert.deepEqual(view.buttons, ["set_aside"]);
});

test("a stopped message offers try again and set aside to a manager only", () => {
	assert.deepEqual(page.describe({ status: "Needs Attention" }, true).buttons, ["try_again", "set_aside"]);
	assert.deepEqual(page.describe({ status: "Needs Attention" }, false).buttons, []);
	assert.equal(page.describe({ status: "Needs Attention" }, true).colour, "red");
});

test("a handled or set-aside message offers nothing", () => {
	assert.deepEqual(page.describe({ status: "Handled" }, true).buttons, []);
	assert.deepEqual(page.describe({ status: "Set Aside" }, true).buttons, []);
});

test("the buttons call the incoming list's own methods", () => {
	assert.equal(page.METHODS.try_again, "cetech_commerce_bridge.receiving.inbox.try_again");
	assert.equal(page.METHODS.set_aside, "cetech_commerce_bridge.receiving.inbox.set_aside");
});
