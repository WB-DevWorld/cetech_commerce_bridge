// Copyright (c) 2026, CETECH Ghana
// License: MIT. See license.txt

const assert = require("node:assert/strict");
const test = require("node:test");

const bulk = require("../../public/js/store_bulk_price.js");

const words = (text, values = []) => text.replace(/\{(\d)\}/g, (_, at) => values[at]);

function page(answers, doc = {}) {
	const seen = { asked: [], intro: "", buttons: {}, said: "", reloaded: false };
	const root = {
		__: words,
		frappe: {
			call: async (asked, args) => {
				seen.asked.push(asked.method || asked, asked.args || args);
				return { message: answers.shift() };
			},
			show_alert: ({ message }) => (seen.said = message),
		},
	};
	const frm = {
		doc: { name: "PRLE-1", selling: 1, disable: 0, apply_on: "Item Code", max_qty: 30, ...doc },
		add_custom_button: (label, press) => (seen.buttons[label] = press),
		reload_doc: () => (seen.reloaded = true),
		set_intro: (text) => (seen.intro = text),
	};
	return { root, frm, seen };
}

test("a last bulk price that ends says so, and one press lets it go on", async () => {
	const { root, frm, seen } = page([{ ends: 30, start: 31, may: true }, "PRLE-2"]);
	assert.equal(await bulk.show(root, frm), true);
	assert.match(seen.intro, /^From 31 pieces every piece costs the full price again, .* ends at 30\. If 31 or more/);
	await seen.buttons["Let this price go on above 30"]();
	assert.deepEqual(seen.asked.slice(2), ["cetech_commerce_bridge.bulk_prices.go_on", { rule: "PRLE-1" }]);
	assert.equal(seen.said, "31 pieces and more now keep this price.");
	assert.equal(seen.reloaded, true);
});

test("who may not make the rule is told what to do, without a button", async () => {
	const { root, frm, seen } = page([{ ends: 30, start: 31, may: false }]);
	await bulk.show(root, frm);
	assert.match(seen.intro, /leave Max Qty empty\.$/);
	assert.deepEqual(seen.buttons, {});
});

test("a price that something follows shows nothing, and other rules ask nothing", async () => {
	const followed = page([null]);
	assert.equal(await bulk.show(followed.root, followed.frm), false);
	assert.equal(followed.seen.intro, "");
	for (const doc of [{ max_qty: 0 }, { disable: 1 }, { selling: 0 }, { apply_on: "Brand" }, { __islocal: 1 }]) {
		const { root, frm, seen } = page([], doc);
		assert.equal(await bulk.show(root, frm), false);
		assert.deepEqual(seen.asked, []);
	}
});
