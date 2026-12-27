const test = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");

const ROOT = path.resolve(__dirname, "..", "..");
const HOOKS = fs.readFileSync(path.join(ROOT, "hooks.py"), "utf8");
const FILES = [...new Set([...HOOKS.matchAll(/"(public\/js\/\w+\.js)"/g)].map((found) => found[1]))].sort();

// Frappe joins the scripts of a form, one app after the other, into one text. An app before ours may
// end its script without a semicolon (the CRM app does, on Sales Order). A script of ours that begins
// with a bracket is then read as a call of what stands before it, and the whole form stays empty.
const BEFORE = "globalThis.calls = 0;\nconst on = () => { globalThis.calls += 1; return undefined; };\non('Sales Order', {})\n";

test("the hooks name the scripts that are joined to forms and pages of others", () => {
	assert.ok(FILES.includes("public/js/store_guided_lead.js"));
	assert.ok(FILES.includes("public/js/store_till.js"));
	assert.ok(FILES.length >= 15);
});

for (const file of FILES) {
	const text = fs.readFileSync(path.join(ROOT, file), "utf8");

	test(`${file} begins a statement of its own`, () => {
		const first = text.split("\n").find((line) => line.trim() && !line.trim().startsWith("//"));
		assert.ok(first.startsWith(";"), `${file} begins with: ${first}`);
	});
}

test("the lead of a form runs behind a script that ends without a semicolon", () => {
	const text = fs.readFileSync(path.join(ROOT, "public/js/store_guided_lead.js"), "utf8");
	const world = vm.createContext({});
	vm.runInContext(BEFORE + text, world);
	assert.equal(world.calls, 1);
	assert.equal(typeof world.storeGuidedLead.leads, "function");
	// Without our semicolon the same text stops, as it did on staging.
	assert.throws(() => vm.runInContext(BEFORE + text.replace("\n;(function", "\n(function"), vm.createContext({})), /is not a function/);
});
