const test = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");

const registered = {};
global.frappe = {
	ui: {
		form: {
			on(doctype, events) {
				registered[doctype] = events;
			},
		},
	},
	call() {
		throw new Error("call before a test spy");
	},
	set_route() {
		throw new Error("route before a test spy");
	},
};
const review = require("../../public/js/woocommerce_plan_snapshot.js");

const APP_ROOT = path.resolve(__dirname, "..", "..");
const MARKER = "TRACEBACK_MARKER_DO_NOT_SHOW";

function createDocument() {
	function matches(node, selector) {
		const attr = /\[data-plan-review="([^"]+)"\]/.exec(selector);
		return Boolean(attr && node.attributes["data-plan-review"] === attr[1]);
	}
	class Node {
		constructor(tag) {
			this.tagName = String(tag).toUpperCase();
			this.children = [];
			this.attributes = {};
			this.listeners = {};
			this.parent = null;
			this._text = "";
		}
		set textContent(value) {
			this._text = value == null ? "" : String(value);
			this.children = [];
		}
		get textContent() {
			return this._text + this.children.map(function (child) { return child.textContent; }).join("");
		}
		get firstChild() {
			return this.children[0] || null;
		}
		set innerHTML(_value) {
			throw new Error("innerHTML is not used for captured text");
		}
		setAttribute(name, value) {
			if (name === "href" || name === "src") {
				throw new Error("executable link");
			}
			this.attributes[name] = String(value);
		}
		appendChild(child) {
			child.parent = this;
			this.children.push(child);
			return child;
		}
		removeChild(child) {
			const index = this.children.indexOf(child);
			if (index >= 0) {
				this.children.splice(index, 1);
			}
			child.parent = null;
			return child;
		}
		addEventListener(type, handler) {
			this.listeners[type] = this.listeners[type] || [];
			this.listeners[type].push(handler);
		}
		click() {
			(this.listeners.click || []).forEach(function (handler) { handler(); });
		}
		querySelector(selector) {
			const found = [];
			walk(this, found);
			return found.find(function (node) { return matches(node, selector); }) || null;
		}
	}
	function walk(node, found) {
		node.children.forEach(function (child) {
			found.push(child);
			walk(child, found);
		});
	}
	return {
		createElement(tag) {
			return new Node(tag);
		},
		walk: walk,
	};
}

function valueFor(section, label) {
	const terms = [];
	section.children.filter(function (node) { return node.tagName === "DL"; }).forEach(function (list) {
		list.children.forEach(function (child) { terms.push(child); });
	});
	for (let index = 0; index < terms.length; index += 1) {
		if (terms[index].tagName === "DT" && terms[index].textContent === label) {
			return terms[index + 1].textContent;
		}
	}
	throw new Error("Missing fact " + label);
}

function tags(section) {
	const found = [];
	(function visit(node) {
		found.push(node.tagName);
		Object.keys(node.attributes).forEach(function (name) {
			if (name === "href" || name === "src") {
				found.push(name);
			}
		});
		node.children.forEach(visit);
	})(section);
	return found;
}

function statusText(view) {
	return view.element.querySelector('[data-plan-review="status"]').textContent;
}

function reasonText(view) {
	return view.element.querySelector('[data-plan-review="reasons"]').textContent;
}

function plan(overrides) {
	return Object.assign(
		{
			blocking_dependencies: [{ message: "Category CAT-1 has no WooCommerce category id on this instance." }],
			remote_verified: false,
			transportable: false,
			unresolved_dependencies: [{ dependency_type: "media", message: "Media MEDIA-1 is not mapped." }],
			variations: [],
			warnings: ["Check the recorded locale copy."],
			target: { environment: "Training" },
		},
		overrides
	);
}

function manifest(listings) {
	return {
		profile: {
			name: "PIM-WOO-00001",
			participating_listings: listings,
		},
		target: {
			instance: { name: "WOO-TRAINING", environment: "Training" },
			surface: { name: "TRAINING-WEB" },
		},
	};
}

function capture(overrides) {
	const listings = overrides.listings || ["LIST-1"];
	const storedPlan = overrides.plan === undefined ? plan() : overrides.plan;
	const storedManifest = overrides.manifest === undefined ? manifest(listings) : overrides.manifest;
	return Object.assign(
		{
			name: "PIM-WPLAN-00001",
			woocommerce_profile: "PIM-WOO-00001",
			product_model: "PUMP-A",
			locale: "en-GB",
			topology: "Simple",
			external_instance: "WOO-TRAINING",
			sales_surface: "TRAINING-WEB",
			captured_by: "reviewer@example.com",
			captured_on: "2026-10-21 12:00:00",
			provider_plan: storedPlan == null ? storedPlan : JSON.stringify(storedPlan),
			material_manifest: storedManifest == null ? storedManifest : JSON.stringify(storedManifest),
		},
		overrides.doc || {}
	);
}

function harness() {
	const documentRef = createDocument();
	const calls = [];
	const routes = [];
	const buttons = [];
	const requests = [];
	return {
		document: documentRef,
		calls: calls,
		routes: routes,
		buttons: buttons,
		requests: requests,
		session: { active: null },
		call(options) {
			calls.push(options);
		},
		setRoute() {
			routes.push(Array.from(arguments));
		},
		request(url) {
			requests.push(url);
			throw new Error("external request");
		},
		addSection() {},
		addButton(label, group, handler) {
			const button = documentRef.createElement("button");
			button.setAttribute("type", "button");
			button.textContent = label;
			button.addEventListener("click", handler);
			buttons.push({ label: label, group: group, button: button });
		},
	};
}

function mount(doc, services) {
	return review.mount({ doc: doc }, services);
}

test("simple and variable captures render recorded facts and keep review wording", function () {
	const services = harness();
	const simpleDoc = capture({ listings: ["LIST-1"] });
	const simple = mount(simpleDoc, services);
	assert.equal(simple.element.textContent.includes(review.BANNER), true);
	assert.equal(valueFor(simple.element, "Profile"), "PIM-WOO-00001");
	assert.equal(valueFor(simple.element, "Product"), "PUMP-A");
	assert.equal(valueFor(simple.element, "Locale"), "en-GB");
	assert.equal(valueFor(simple.element, "Instance"), "WOO-TRAINING");
	assert.equal(valueFor(simple.element, "Environment"), "Training");
	assert.equal(valueFor(simple.element, "Surface"), "TRAINING-WEB");
	assert.equal(valueFor(simple.element, "Topology"), "Simple");
	assert.equal(valueFor(simple.element, "Participating listings"), "LIST-1");
	assert.equal(valueFor(simple.element, "Variation count"), "0");
	assert.equal(valueFor(simple.element, "Captured by"), "reviewer@example.com");
	assert.equal(valueFor(simple.element, "Captured on"), "2026-10-21 12:00:00");
	assert.equal(simple.element.textContent.includes("Category CAT-1"), true);
	assert.equal(simple.element.textContent.includes("Media MEDIA-1"), true);
	assert.equal(simple.element.textContent.includes("Check the recorded locale copy."), true);
	assert.equal(simple.element.textContent.includes("Recorded remote verified: No."), true);
	assert.equal(simple.element.textContent.includes("Recorded transportable flag: No."), true);
	assert.equal(simple.element.textContent.includes("ready to publish"), true);
	assert.equal(simple.element.textContent.includes("Technical capture"), true);
	assert.equal(statusText(simple), review.STATUS.not_checked);

	const variablePlan = plan({
		variations: [{ listing: "LIST-1" }, { listing: "LIST-2" }],
		transportable: true,
		warnings: [],
	});
	const variable = mount(
		capture({
			listings: ["LIST-1", "LIST-2"],
			plan: variablePlan,
			doc: { name: "PIM-WPLAN-00002", topology: "Variable" },
		}),
		services
	);
	assert.equal(valueFor(variable.element, "Topology"), "Variable");
	assert.equal(valueFor(variable.element, "Participating listings"), "LIST-1LIST-2");
	assert.equal(valueFor(variable.element, "Variation count"), "2");
	assert.equal(variable.element.textContent.includes("Recorded transportable flag: Yes."), true);
	assert.equal(variable.element.textContent.includes(review.BANNER), true);
	assert.equal(JSON.stringify(simpleDoc), JSON.stringify(capture({ listings: ["LIST-1"] })));
});

test("missing and malformed stored JSON stay inert and do not invent counts", function () {
	const services = harness();
	const doc = capture({
		plan: null,
		manifest: null,
		doc: {
			provider_plan: "{not-json<script>",
			material_manifest: "<img src='https://evil.test/a.png'>",
			product_model: "",
			locale: null,
		},
	});
	const before = JSON.stringify(doc);
	const view = mount(doc, services);
	assert.equal(view.element.textContent.includes("Stored plan details are unavailable."), true);
	assert.equal(view.element.textContent.includes("Stored manifest details are unavailable."), true);
	assert.equal(valueFor(view.element, "Product"), "Not recorded");
	assert.equal(valueFor(view.element, "Locale"), "Not recorded");
	assert.equal(valueFor(view.element, "Participating listings"), "Not recorded");
	assert.equal(valueFor(view.element, "Variation count"), "Not recorded");
	assert.equal(view.element.textContent.includes("Not recorded"), true);
	assert.equal(tags(view.element).includes("SCRIPT"), false);
	assert.equal(tags(view.element).includes("IMG"), false);
	assert.equal(JSON.stringify(doc), before);
	assert.equal(services.requests.length, 0);
	assert.equal(services.calls.length, 0);
});

test("captured markup and addresses render as text without a request or executable link", function () {
	const hostile = "<img src=\"https://evil.test/a.png\" onerror=\"alert(1)\"><a href=\"https://evil.test/go\">open</a><script>alert(1)</script>";
	const services = harness();
	const view = mount(
		capture({
			plan: plan({
				warnings: [hostile],
				blocking_dependencies: [{ message: hostile }],
			}),
			manifest: {
				profile: { participating_listings: ["LIST-1"] },
				target: { instance: { environment: "https://shop.example/secret-path" } },
			},
			doc: { product_model: hostile },
		}),
		services
	);
	const seen = tags(view.element);
	assert.equal(seen.includes("IMG"), false);
	assert.equal(seen.includes("A"), false);
	assert.equal(seen.includes("SCRIPT"), false);
	assert.equal(seen.includes("href"), false);
	assert.equal(seen.includes("src"), false);
	assert.equal(view.element.textContent.includes(hostile), true);
	assert.equal(view.element.textContent.includes("https://shop.example/secret-path"), true);
	assert.equal(services.requests.length, 0);
	assert.equal(services.calls.length, 0);
});

test("check currentness uses only the accepted method and clears a positive result on failure", function () {
	const services = harness();
	const doc = capture({});
	const before = JSON.stringify(doc);
	const view = mount(doc, services);
	const sectionButton = view.element.querySelector('[data-plan-review="check"]');
	assert.equal(sectionButton.attributes.type, "button");
	sectionButton.click();
	sectionButton.click();
	assert.equal(services.calls.length, 1);
	assert.equal(services.calls[0].method, review.CURRENTNESS_METHOD);
	assert.deepEqual(services.calls[0].args, { capture_name: "PIM-WPLAN-00001" });
	assert.equal(statusText(view), review.STATUS.checking);
	services.calls[0].callback({ message: { current: true, reasons: [] } });
	assert.equal(statusText(view), review.STATUS.matches);
	assert.equal(view.element.textContent.includes("not approval"), true);
	view.check();
	assert.equal(services.calls.length, 2);
	assert.equal(statusText(view), review.STATUS.checking);
	assert.equal(reasonText(view).includes("not approval"), false);
	services.calls[0].callback({ message: { current: true, reasons: [] } });
	assert.equal(statusText(view), review.STATUS.checking);
	services.calls[1].callback({ exc: "Traceback " + MARKER, message: { current: true, reasons: [] } });
	assert.equal(statusText(view), review.STATUS.unable);
	assert.equal(view.element.textContent.includes(review.STATUS.matches), false);
	assert.equal(view.element.textContent.includes(MARKER), false);
	view.check();
	services.calls[2].error({ message: MARKER, stack: MARKER });
	assert.equal(statusText(view), review.STATUS.unable);
	assert.equal(view.element.textContent.includes(MARKER), false);
	view.check();
	services.calls[3].callback({
		message: { current: false, reasons: ["plan_changed", "<script>alert(1)</script>"] },
	});
	assert.equal(statusText(view), review.STATUS.needs_capture);
	assert.equal(reasonText(view).includes("store plan would now be different"), true);
	assert.equal(reasonText(view).includes("Another difference was reported."), true);
	view.check();
	services.calls[4].callback({ message: { current: true, reasons: [] } });
	view.check();
	services.calls[5].callback({ message: { current: false, reasons: ["source_unreadable"] } });
	assert.equal(statusText(view), review.STATUS.unable);
	assert.equal(view.element.textContent.includes(review.STATUS.matches), false);
	assert.equal(view.element.textContent.includes(review.STATUS.needs_capture), false);
	assert.equal(reasonText(view).includes("could not be read"), true);
	assert.equal(reasonText(view).includes("not checked"), true);
	view.check();
	services.calls[6].callback({ message: { current: false, reasons: ["missing_capture", "plan_changed"] } });
	assert.equal(statusText(view), review.STATUS.unable);
	assert.equal(reasonText(view).includes("store plan would now be different"), false);
	view.check();
	services.calls[7].callback({ message: { current: false, reasons: ["material_input_changed"] } });
	assert.equal(statusText(view), review.STATUS.needs_capture);
	assert.equal(reasonText(view).includes("What the plan is made from has changed"), true);
	assert.equal(tags(view.element).includes("SCRIPT"), false);
	assert.equal(services.calls.every(function (call) { return call.method === review.CURRENTNESS_METHOD; }), true);
	assert.equal(services.requests.length, 0);
	assert.equal(services.routes.length, 0);
	assert.equal(JSON.stringify(doc), before);
});

test("registered refresh invalidates pending checks on the form", function () {
	const documentRef = createDocument();
	const calls = [];
	const sections = [];
	const buttons = [];
	global.document = documentRef;
	global.frappe.call = function (options) {
		calls.push(options);
	};
	global.frappe.set_route = function () {
		throw new Error("route is not part of currentness");
	};
	const frm = {
		doc: capture({}),
		dashboard: {
			add_section(element) {
				sections.push(element);
			},
		},
		add_custom_button(label, handler) {
			const button = documentRef.createElement("button");
			button.setAttribute("type", "button");
			button.textContent = label;
			button.addEventListener("click", handler);
			buttons.push(button);
		},
	};
	function latestCheck() {
		const matches = buttons.filter(function (button) {
			return button.textContent === "Check currentness";
		});
		return matches[matches.length - 1];
	}
	const refresh = registered["PIM WooCommerce Plan Snapshot"].refresh;
	assert.equal(typeof refresh, "function");
	assert.equal(refresh.length, 1);

	refresh(frm);
	const first = sections[0];
	const firstCheck = latestCheck();
	firstCheck.click();
	firstCheck.click();
	assert.equal(calls.length, 1);
	assert.equal(calls[0].method, review.CURRENTNESS_METHOD);
	assert.deepEqual(calls[0].args, { capture_name: "PIM-WPLAN-00001" });
	assert.equal(statusText({ element: first }), review.STATUS.checking);
	const staleA = calls[0];

	refresh(frm);
	const refreshed = sections[1];
	assert.equal(statusText({ element: refreshed }), review.STATUS.not_checked);
	staleA.callback({ message: { current: true, reasons: [] }, exc: MARKER });
	assert.equal(statusText({ element: refreshed }), review.STATUS.not_checked);
	assert.equal(statusText({ element: first }), review.STATUS.checking);
	assert.equal(first.textContent.includes(MARKER), false);
	assert.equal(refreshed.textContent.includes(MARKER), false);

	latestCheck().click();
	const pendingRefresh = calls[1];
	frm.doc = capture({ doc: { name: "PIM-WPLAN-00009" } });
	refresh(frm);
	const recordB = sections[2];
	assert.equal(statusText({ element: recordB }), review.STATUS.not_checked);
	pendingRefresh.callback({ message: { current: true, reasons: [] } });
	assert.equal(statusText({ element: recordB }), review.STATUS.not_checked);
	assert.equal(statusText({ element: refreshed }), review.STATUS.checking);
	latestCheck().click();
	latestCheck().click();
	assert.equal(calls.length, 3);
	assert.equal(calls[2].args.capture_name, "PIM-WPLAN-00009");
	calls[2].callback({ message: { current: true, reasons: [] } });
	assert.equal(statusText({ element: recordB }), review.STATUS.matches);
	latestCheck().click();
	assert.equal(statusText({ element: recordB }), review.STATUS.checking);
	calls[2].callback({ message: { current: true, reasons: [] } });
	assert.equal(statusText({ element: recordB }), review.STATUS.checking);
	calls[3].callback({ message: { current: false, reasons: ["plan_changed"] } });
	assert.equal(statusText({ element: recordB }), review.STATUS.needs_capture);
	assert.equal(calls.every(function (call) { return call.method === review.CURRENTNESS_METHOD; }), true);
});

test("open profile is a desk route and a read-only check adds no other authority", function () {
	const services = harness();
	const view = mount(capture({}), services);
	const open = services.buttons.find(function (button) { return button.label === "Open profile"; });
	open.button.click();
	assert.deepEqual(services.routes, [["Form", "PIM WooCommerce Publication Profile", "PIM-WOO-00001"]]);
	const check = services.buttons.find(function (button) { return button.label === "Check currentness"; });
	check.button.click();
	assert.equal(services.calls[0].method, review.CURRENTNESS_METHOD);
	assert.equal(services.routes.length, 1);
	const unsafe = harness();
	mount(capture({ doc: { woocommerce_profile: "https://evil.test/profile" } }), unsafe);
	assert.equal(unsafe.buttons.some(function (button) { return button.label === "Open profile"; }), false);
	assert.equal(tags(view.element).includes("A"), false);
});

test("native hook registers the plan snapshot script that exists on disk", function () {
	const hooks = fs.readFileSync(path.join(APP_ROOT, "hooks.py"), "utf8");
	const match = /"PIM WooCommerce Publication Profile": "([^"]+)"[\s\S]*?"PIM WooCommerce Plan Snapshot": "([^"]+)"/.exec(
		hooks
	);
	assert.ok(match);
	assert.equal(match[2], "public/js/woocommerce_plan_snapshot.js");
	assert.equal(fs.existsSync(path.join(APP_ROOT, match[1])), true);
	assert.equal(fs.existsSync(path.join(APP_ROOT, match[2])), true);
});

test("the review names each variation by what the customer chooses", () => {
	const services = harness();
	const paint = plan({
		variations: [
			{
				listing: "LIST-1",
				document: {
					sku: "PAINT-4-CREAM",
					attributes: [
						{ name: "Colour", option: "Cream" },
						{ name: "Volume", option: "4 L" },
					],
				},
			},
			{
				listing: "LIST-2",
				document: { sku: "PAINT-10-GREY", attributes: [{ name: "Colour", option: "Grey" }, { name: "Volume", option: null }] },
			},
		],
	});
	const view = mount(
		capture({ listings: ["LIST-1", "LIST-2"], plan: paint, doc: { name: "PIM-WPLAN-00009", topology: "Variable" } }),
		services
	);
	assert.equal(valueFor(view.element, "Variation count"), "2");
	assert.equal(
		valueFor(view.element, "Variations"),
		"Colour: Cream, Volume: 4 L (PAINT-4-CREAM)Colour: Grey, Volume: no value (PAINT-10-GREY)"
	);

	const single = mount(capture({ listings: ["LIST-1"] }), services);
	assert.throws(() => valueFor(single.element, "Variations"), /Missing fact Variations/);
});

test("a record's name is shown before its code where the form holds one, and the code always stays", function () {
	const services = harness();
	const asked = [];
	const titles = {
		"PIM Product Model|PUMP-A": "Silverine surface pump",
		"PIM Sales Surface|TRAINING-WEB": "Training web store",
		"PIM Listing|LIST-1": "Silverine surface pump - 1 piece",
		// A name equal to the code adds nothing and is not repeated.
		"PIM External Instance|WOO-TRAINING": "WOO-TRAINING",
		// Text from a record is shown as text, never as markup.
		"Language|en-GB": "<b>English</b>",
	};
	services.linkTitle = function (doctype, name) {
		asked.push(doctype + "|" + name);
		if (doctype === "PIM WooCommerce Publication Profile") {
			throw new Error("no title for this one");
		}
		return titles[doctype + "|" + name];
	};
	const view = mount(capture({ listings: ["LIST-1", "LIST-2"] }), services);
	assert.equal(valueFor(view.element, "Product"), "Silverine surface pump (PUMP-A)");
	assert.equal(valueFor(view.element, "Surface"), "Training web store (TRAINING-WEB)");
	assert.equal(valueFor(view.element, "Instance"), "WOO-TRAINING");
	assert.equal(valueFor(view.element, "Locale"), "<b>English</b> (en-GB)");
	assert.equal(valueFor(view.element, "Profile"), "PIM-WOO-00001");
	assert.equal(
		valueFor(view.element, "Participating listings"),
		"Silverine surface pump - 1 piece (LIST-1)LIST-2"
	);
	assert.equal(asked.includes("PIM Listing|LIST-2"), true);
	assert.equal(services.calls.length, 0, "names come from what the form already holds");
});

test("without names the review reads exactly as before, and nothing recorded is given a name", function () {
	const services = harness();
	services.linkTitle = function () { return "Some name"; };
	const view = mount(capture({ doc: { product_model: null }, manifest: null }), services);
	assert.equal(valueFor(view.element, "Product"), "Not recorded");
	assert.equal(valueFor(view.element, "Participating listings"), "Not recorded");
});
