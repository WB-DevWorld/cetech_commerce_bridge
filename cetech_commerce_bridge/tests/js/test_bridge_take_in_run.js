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

test("the page says what undos took back since the run, its numbers kept as the run left them", () => {
	const said = (undone) =>
		run
			.describe({ status: "Finished" }, true, undone)
			.undone.map((line) => run.fill(line[0], line[1]))
			.join(" ");
	assert.equal(said(null), "");
	assert.equal(said({ batches: 0, products: 0 }), "");
	// The rehearsal of 5 Dec 2026: four batches undone, the page still said 82 taken in.
	assert.equal(
		said({ batches: 4, products: 82 }),
		"Since this run, 4 of its intake batches were undone. 82 products this run took in are no longer in the PIM: they are back in the holding list, and a later run can take them in again. The numbers below are as the run left them."
	);
	assert.equal(
		said({ batches: 1, products: 1 }),
		"Since this run, 1 of its intake batches was undone. 1 product this run took in is no longer in the PIM: it is back in the holding list, and a later run can take it in again. The numbers below are as the run left them."
	);
	assert.equal(run.describe({ status: "Finished" }, true).undone.length, 0);
	// Every product a later run took in again: the batches are said, no products out of the PIM.
	assert.equal(
		said({ batches: 2, products: 0 }),
		"Since this run, 2 of its intake batches were undone. The numbers below are as the run left them."
	);
});
