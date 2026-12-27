const test = require("node:test");
const assert = require("node:assert/strict");
const path = require("node:path");

const JS = path.resolve(__dirname, "..", "..", "public", "js");
const count = require(path.join(JS, "store_guided_count.js"));

const line = (more) =>
	Object.assign({ item: "R-1", title: "Garden <Rope>", warehouse: "Stores", uom: "Nos", needs: 2, books: 0, cost: 20, cost_words: "An estimate: ...", keeps_cost: false, numbered: false }, more);
const FOUND = { sales_order: "SO-7", currency: "GHS", lines: [line(), line({ item: "R-2", books: 1, keeps_cost: true }), line({ item: "R-3", numbered: true })] };

test("each product asks how many are there, and what one cost only where ERPNext has no cost to keep", () => {
	const boxes = count.fields(FOUND);
	const named = (name) => boxes.find((box) => box.fieldname === name);
	assert.match(named("about_0").options, /Garden &lt;Rope&gt;/);
	assert.match(named("about_0").options, /This order needs 2\. By the books Stores has 0\./);
	assert.deepEqual([named("cost_0").default, named("cost_0").label], [20, "What did one cost us, in GHS?"]);
	assert.ok(named("qty_1") && !named("cost_1"));
	assert.match(named("keeps_1").options, /GHS 20\.00/);
	assert.ok(!named("qty_2"));
	assert.match(named("own_2").options, /serial numbers or batches/);
});

test("a product whose count was left empty is not counted, and none at all is", () => {
	assert.deepEqual(count.counted(FOUND, { qty_1: 0, cost_0: 20 }), [{ item: "R-2", warehouse: "Stores", books: 1, qty: 0, cost: undefined }]);
	assert.deepEqual(count.counted(FOUND, { cost_0: 20, qty_0: null }), []);
});

test("what was counted is booked once, said, and the order is read afresh", () => {
	const calls = [];
	const said = [];
	let dialog, again = 0;
	class Dialog {
		constructor(options) {
			this.options = options;
			this.open = true;
			dialog = this;
		}
		show() {}
		hide() {
			this.open = false;
		}
		get_values() {
			return this.values;
		}
	}
	const frappe = {
		ui: { Dialog },
		show_alert: (alert) => said.push(alert.message),
		call: (options) => (calls.push([options.method, options.args]), options.callback({ message: options.method.endsWith("to_count") ? FOUND : { said: "Garden <Rope>: 5 in Stores now." } })),
	};
	count.open({ sales_order: "SO-7" }, { frappe, reload: () => (again += 1) });
	dialog.values = {};
	dialog.options.primary_action();
	assert.equal(calls.length, 1);
	assert.ok(dialog.open);
	dialog.values = { qty_0: 5, cost_0: 21 };
	dialog.options.primary_action();
	assert.equal(calls[1][0], "cetech_commerce_bridge.guided.counting.count");
	assert.deepEqual(JSON.parse(calls[1][1].lines), [{ item: "R-1", warehouse: "Stores", books: 0, qty: 5, cost: 21 }]);
	assert.deepEqual([dialog.open, again, said.at(-1)], [false, 1, "Garden &lt;Rope&gt;: 5 in Stores now."]);
});
