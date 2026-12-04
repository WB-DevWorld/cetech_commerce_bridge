const test = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");

global.frappe = { ui: { form: { on() {} } } };

const DOCTYPES = path.resolve(__dirname, "..", "..", "commerce_bridge", "doctype");
const run = require(path.join(DOCTYPES, "bridge_take_in_run", "bridge_take_in_run.js"));
const connection = require(path.join(DOCTYPES, "bridge_store_connection", "bridge_store_connection.js"));
const meta = JSON.parse(fs.readFileSync(path.join(DOCTYPES, "bridge_take_in_run", "bridge_take_in_run.json"), "utf8"));
const statuses = meta.fields.find((field) => field.fieldname === "status").options.split("\n");

test("every status of a take-in run has a line and a colour", () => {
	for (const status of statuses) {
		assert.ok(run.TEXT[status], status);
		assert.ok(run.COLOUR[status], status);
	}
});

test("a working run may be stopped once, and a stopped or failed one taken further, by a manager", () => {
	assert.deepEqual(run.describe({ status: "Running" }, true).buttons, ["stop", "exceptions", "batches"]);
	assert.deepEqual(run.describe({ status: "Running", stop_requested: 1 }, true).buttons, ["exceptions", "batches"]);
	assert.deepEqual(run.describe({ status: "Running" }, false).buttons, ["exceptions", "batches"]);
	assert.deepEqual(run.describe({ status: "Stopped" }, true).buttons, ["go_on", "exceptions", "batches"]);
	assert.deepEqual(run.describe({ status: "Failed" }, true).buttons, ["go_on", "exceptions", "batches"]);
	assert.deepEqual(run.describe({ status: "Failed" }, false).buttons, ["exceptions", "batches"]);
	assert.deepEqual(run.describe({ status: "Finished" }, true).buttons, ["exceptions", "batches"]);
});

test("the page loads itself again only while the run works", () => {
	assert.equal(run.describe({ status: "Waiting" }, true).reload, true);
	assert.equal(run.describe({ status: "Running" }, true).reload, true);
	assert.equal(run.describe({ status: "Finished" }, true).reload, false);
	assert.equal(run.describe({ status: "Stopped" }, true).reload, false);
});

test("the connection's button starts the take-in", () => {
	assert.equal(connection.TAKE_IN, "cetech_commerce_bridge.woocommerce.take_in_imported.start_take_in");
	assert.equal(run.STOP, "cetech_commerce_bridge.woocommerce.take_in_imported.stop_take_in");
	assert.equal(run.GO_ON, "cetech_commerce_bridge.woocommerce.take_in_imported.go_on");
});
