const test = require("node:test");
const assert = require("node:assert/strict");
const path = require("node:path");

global.frappe = { ui: { form: { on() {} } } };

const page = require(path.resolve(__dirname, "..", "..", "commerce_bridge", "doctype", "bridge_store_product", "bridge_store_product.js"));

test("a waiting main product with a suggestion offers all three intake steps", () => {
	assert.deepEqual(page.describe({ kind: "Simple", intake_state: "Waiting", suggested_model: "PIM-PM-1" }, true).buttons, ["confirm", "choose", "take_in", "later"]);
});

test("without a suggestion a person may still choose a PIM product or leave it for later", () => {
	assert.deepEqual(page.describe({ kind: "Variable", intake_state: "Waiting" }, true).buttons, ["choose", "take_in", "later"]);
});

test("variations, decided products, gone products and other roles get no intake steps", () => {
	assert.deepEqual(page.describe({ kind: "Variation", intake_state: "Waiting", suggested_model: "X" }, true).buttons, []);
	assert.deepEqual(page.describe({ kind: "Simple", intake_state: "Matched by a Person", suggested_model: "X" }, true).buttons, []);
	assert.deepEqual(page.describe({ kind: "Simple", gone_from_store: 1, suggested_model: "X" }, true).buttons, []);
	assert.deepEqual(page.describe({ kind: "Simple", intake_state: "Waiting", suggested_model: "X" }, false).buttons, []);
});

test("the steps call the intake's own methods", () => {
	assert.equal(page.METHODS.confirm, "cetech_commerce_bridge.woocommerce.intake.confirm_matches");
	assert.equal(page.METHODS.later, "cetech_commerce_bridge.woocommerce.intake.leave_for_later");
});

test("taking in as new calls the take-in's own method", () => {
	assert.equal(page.METHODS.take_in, "cetech_commerce_bridge.woocommerce.take_in.take_in_as_new");
});
