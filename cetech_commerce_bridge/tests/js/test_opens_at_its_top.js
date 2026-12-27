// A form opened from far down a list stands at its top, where the line says what to do.
const test = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");

const FILE = path.resolve(__dirname, "..", "..", "public", "js", "store_every_page.js");

function desk() {
	const frame = { scrollTop: 0 };
	let route = [];
	let told = null;
	const root = {
		document: { querySelector: (what) => (what === ".main-section" ? frame : null) },
		frappe: { get_route: () => route },
		jQuery: () => ({ on: (name, act) => name === "page-change" && (told = act) }),
	};
	root.globalThis = root;
	vm.runInNewContext(fs.readFileSync(FILE, "utf8"), root);
	return {
		// Somebody read down to 900, and then goes to this address on this page.
		go(address, page) {
			frame.scrollTop = 900;
			route = address;
			told({}, page);
			return frame.scrollTop;
		},
	};
}

test("a form and an order's page open at their top, from wherever the row stood", () => {
	const at = desk();
	const home = { id: "page-store-home" };
	const form = { id: "page-Form/Payment Entry" };
	assert.equal(at.go(["store-home"], home), 0);
	assert.equal(at.go(["store-home", "order", "a"], home), 0);
	assert.equal(at.go(["store-home", "order", "b"], home), 0);
	assert.equal(at.go(["Form", "Payment Entry", "PAY-1"], form), 0);
	assert.equal(at.go(["Form", "Payment Entry", "PAY-2"], form), 0);
});

test("the same address told twice moves nobody who is reading", () => {
	const at = desk();
	const form = { id: "page-Form/Sales Order" };
	assert.equal(at.go(["Form", "Sales Order", "SO-1"], form), 0);
	assert.equal(at.go(["Form", "Sales Order", "SO-1"], form), 900);
});

test("a list keeps its place, and a form opened from it again starts at its top", () => {
	const at = desk();
	const form = { id: "page-Form/Sales Order" };
	assert.equal(at.go(["Form", "Sales Order", "SO-1"], form), 0);
	assert.equal(at.go(["List", "Sales Order", "List"], { id: "page-List/Sales Order/List", disable_scroll_to_top: true }), 900);
	assert.equal(at.go(["Form", "Sales Order", "SO-1"], form), 0);
});

test("a page that changes its own address moves itself", () => {
	const at = desk();
	const page = { id: "page-pim-home" };
	assert.equal(at.go(["pim-home", "product", "x", "step-3"], page), 0);
	assert.equal(at.go(["pim-home", "product", "x", "step-3", "surface"], page), 900);
});
