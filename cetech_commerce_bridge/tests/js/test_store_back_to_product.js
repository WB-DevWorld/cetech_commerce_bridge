const test = require("node:test");
const assert = require("node:assert/strict");

const back = require("../../public/js/store_back_to_product.js");
const esc = (text) => String(text).replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/"/g, "&quot;");
const t = (text) => text;
const PRODUCT = ["pim-home", "product", "PIM-PM-1", "step-3", "one_shop", "en-GH", "ghana"];

test("the way back is the product's page this tab showed last before the form, with its shop and market", () => {
	const form = [["Form", back.WISH, "new"], ["Form", back.WISH, "new-1"], ["Form", back.WISH, "abc"]];
	assert.deepEqual(back.cameFrom([["List", "Item"], PRODUCT, ...form]), PRODUCT);
	assert.deepEqual(back.cameFrom([["pim", ...PRODUCT], ["Form", back.SET_UP, "abc"]]), PRODUCT);
	// From a list, from My Work, or straight by a link: no product, no line.
	assert.equal(back.cameFrom([PRODUCT, ["List", back.WISH], ...form]), null);
	assert.equal(back.cameFrom([["pim-home"], ...form]), null);
	assert.equal(back.cameFrom([]), null);
	assert.equal(back.cameFrom(undefined), null);
});

test("the way back is light until the form is saved, and dark afterwards", () => {
	const before = back.lineHtml({ doctype: back.WISH, back: PRODUCT, saved: false }, esc, t);
	assert.match(before, /You came from the product's page/);
	assert.match(before, /where it differs from the shop's set-up/);
	assert.match(before, /<a class="btn btn-sm btn-default" href="\/desk\/pim-home\/product\/PIM-PM-1\/step-3\/one_shop\/en-GH\/ghana" data-back-to-product>Return to the product</);
	// Frappe puts the cursor in the first box or button of a new form: this is neither.
	assert.doesNotMatch(before, /<button|<input/);
	const after = back.lineHtml({ doctype: back.SET_UP, back: ["pim-home", "product", 'a"b'], saved: true }, esc, t);
	assert.match(after, /class="cb-guide-title">Saved</);
	assert.match(after, /btn-primary" href="\/desk\/pim-home\/product\/a%22b"/);
});
