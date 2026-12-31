// Copyright (c) 2026, CETECH Ghana
// License: MIT. See license.txt

// The Tab key in a table that stands in a window: what was typed is taken before Frappe closes the row
// (store_every_page.js). The opening cash of a shift became 0.00 that way.
const test = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");

const FILE = path.resolve(__dirname, "..", "..", "public", "js", "store_every_page.js");

function desk() {
	const taken = [];
	let pressed = null;
	const root = {
		document: { addEventListener: (name, act, first) => name === "keydown" && first === true && (pressed = act) },
		jQuery: (box) => ({ on: () => {}, trigger: (event) => taken.push([box.name, event]) }),
	};
	root.globalThis = root;
	vm.runInNewContext(fs.readFileSync(FILE, "utf8"), root);
	return { taken, press: (key, target) => pressed({ key, target }) };
}

const box = (name, { window = true, type = "text", kind = "Currency" } = {}) => ({
	name,
	type,
	getAttribute: () => kind,
	matches: (what) => window && what === ".modal .grid-row input",
});

test("Tab takes what was typed, before Frappe hears of the key", () => {
	const at = desk();
	at.press("Tab", box("opening_amount"));
	assert.deepEqual(at.taken, [["opening_amount", "change"]]);
});

test("another key, a table of a form, a tick and a name from a list stay with Frappe", () => {
	const at = desk();
	at.press("Enter", box("opening_amount"));
	at.press("Tab", box("rate", { window: false }));
	at.press("Tab", box("take_it", { type: "checkbox", kind: "Check" }));
	at.press("Tab", box("mode_of_payment", { kind: "Link" }));
	at.press("Tab", null);
	assert.deepEqual(at.taken, []);
});
