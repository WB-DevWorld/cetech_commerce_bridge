const test = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");

global.frappe = { ui: { form: { on() {} } } };

const DOCTYPES = path.resolve(__dirname, "..", "..", "commerce_bridge", "doctype");
const run = require(path.join(DOCTYPES, "bridge_import_run", "bridge_import_run.js"));
const connection = require(path.join(DOCTYPES, "bridge_store_connection", "bridge_store_connection.js"));
const meta = JSON.parse(fs.readFileSync(path.join(DOCTYPES, "bridge_import_run", "bridge_import_run.json"), "utf8"));
const statuses = meta.fields.find((field) => field.fieldname === "status").options.split("\n");

test("every status of a run has a line and a colour", () => {
	for (const status of statuses) {
		assert.ok(run.TEXT[status], status);
		assert.ok(run.COLOUR[status], status);
	}
});

test("a running import may be stopped by a manager, once", () => {
	assert.deepEqual(run.describe({ status: "Running" }, true).buttons, ["stop", "products"]);
	assert.deepEqual(run.describe({ status: "Running", stop_requested: 1 }, true).buttons, ["products"]);
	assert.deepEqual(run.describe({ status: "Running" }, false).buttons, ["products"]);
	assert.deepEqual(run.describe({ status: "Finished" }, true).buttons, ["products"]);
});

test("products can be brought in only over a connection that works", () => {
	assert.deepEqual(connection.describe({ last_test_result: "Works" }, true).buttons, ["test", "import", "check_again"]);
	assert.deepEqual(connection.describe({ last_test_result: "Refused" }, true).buttons, ["test", "check_again"]);
	assert.equal(connection.IMPORT, "cetech_commerce_bridge.woocommerce.catalogue_import.start_import");
});
