const test = require("node:test");
const assert = require("node:assert/strict");

const registered = {};
global.frappe = {
	ui: {
		form: {
			on(doctype, events) {
				registered[doctype] = events;
			},
		},
	},
};
global.__ = function (text) {
	return text;
};
const profile = require("../../public/js/woocommerce_publication_profile.js");

const DOCTYPE = "PIM WooCommerce Publication Profile";

test("the Listing box offers only this product's listings in this place and language", function () {
	assert.deepEqual(
		profile.listingFilters({ product_model: "gloves", sales_surface: "web_store", locale: "en-GH" }),
		{ product_model: "gloves", sales_surface: "web_store", locale: "en-GH" }
	);
});

test("a part of the profile that is not chosen yet does not narrow the Listing box", function () {
	assert.deepEqual(profile.listingFilters({ product_model: "gloves", sales_surface: "", locale: null }), {
		product_model: "gloves",
	});
	assert.deepEqual(profile.listingFilters({}), {});
	assert.deepEqual(profile.listingFilters(null), {});
	assert.deepEqual(profile.listingFilters({ product_model: "   " }), {});
});

test("the Sales Surface box follows the External Instance once one is chosen", function () {
	assert.deepEqual(profile.surfaceFilters({ external_instance: "cetech_store" }), {
		external_instance: "cetech_store",
	});
	assert.deepEqual(profile.surfaceFilters({ external_instance: "" }), {});
	assert.deepEqual(profile.surfaceFilters(undefined), {});
});

test("the form sets both boxes up, and reads the profile again each time a box is opened", function () {
	const queries = {};
	const frm = {
		doc: { product_model: "gloves", sales_surface: "web_store", locale: "en-GH", external_instance: "store" },
		set_query(fieldname, second, third) {
			const table = typeof second === "string" ? second : "";
			queries[table ? table + "." + fieldname : fieldname] = typeof second === "function" ? second : third;
		},
	};
	registered[DOCTYPE].setup(frm);
	assert.deepEqual(Object.keys(queries).sort(), ["participating_listings.listing", "sales_surface"]);
	assert.equal(queries["participating_listings.listing"]().filters.product_model, "gloves");
	frm.doc.product_model = "boots";
	assert.equal(queries["participating_listings.listing"]().filters.product_model, "boots");
	assert.deepEqual(queries.sales_surface().filters, { external_instance: "store" });
	// A form without set_query is left alone.
	profile.setQueries(null);
	profile.setQueries({});
});

test("the capture button is for a saved profile and for a Manager", function () {
	const added = [];
	function frmFor(isNew) {
		return {
			doc: { name: "PIM-WOO-00001" },
			is_new() { return isNew; },
			add_custom_button(label, handler, group) { added.push([label, group]); },
		};
	}
	function desk(user, roles) {
		return { session: { user: user }, user: { has_role(role) { return roles.includes(role); } } };
	}
	profile.addCaptureButton(frmFor(false), desk("editor@example.com", ["PIM Editor"]));
	profile.addCaptureButton(frmFor(true), desk("manager@example.com", ["PIM Manager"]));
	assert.deepEqual(added, []);
	profile.addCaptureButton(frmFor(false), desk("manager@example.com", ["PIM Manager"]));
	assert.deepEqual(added, [["Capture plan for review", "Publication"]]);
});

test("the send button is for a saved profile and for a Manager, and asks before listing", function () {
	const added = [];
	const calls = [];
	let shown = null;
	function frmFor(isNew) {
		return {
			doc: { name: "PIM-WOO-00001", external_instance: "staging_shop" },
			is_new() { return isNew; },
			add_custom_button(label, handler, group) { added.push([label, group, handler]); },
		};
	}
	function desk(user, roles) {
		return {
			session: { user: user },
			user: { has_role(role) { return roles.includes(role); } },
			confirm(question, yes) { calls.push(["confirm", question]); yes(); },
			call(options) {
				calls.push(["call", options.method, options.args]);
				options.callback({ message: { listed: 2, already: 0 } });
			},
			msgprint(message) { shown = message; },
		};
	}
	profile.addSendButton(frmFor(false), desk("editor@example.com", ["PIM Editor"]));
	profile.addSendButton(frmFor(true), desk("manager@example.com", ["PIM Manager"]));
	assert.deepEqual(added, []);
	const manager = desk("manager@example.com", ["PIM Manager"]);
	profile.addSendButton(frmFor(false), manager);
	assert.deepEqual(added.map((row) => [row[0], row[1]]), [["Send to the store", "Publication"]]);
	added[0][2]();
	assert.equal(calls[0][0], "confirm");
	assert.match(calls[0][1], /hidden draft/);
	assert.match(calls[0][1], /never its price, stock or whether it shows/);
	assert.deepEqual(calls[1], [
		"call",
		"cetech_commerce_bridge.woocommerce.publishing.send_to_store",
		{ profile_name: "PIM-WOO-00001" },
	]);
	assert.match(shown.message, /put on the send list/);
});

test("the words after sending say when nothing new was listed", function () {
	assert.match(profile.sentWords({ listed: 0, already: 3 }), /already on the send list/);
	// Rule 12, numbers agree with their words (the staff guide's walk, 30 Nov 2026): no "change(s)".
	assert.equal(
		profile.sentWords({ listed: 1, already: 0 }),
		"1 change put on the send list. It goes to the store when it is Live and its connection allows sending; until then it waits, and the list says why."
	);
	assert.match(profile.sentWords({ listed: 2, already: 0 }), /^\{0\} changes put on the send list\. .*they wait, and the list says why\.$/);
	assert.doesNotMatch(profile.sentWords({ listed: 2, already: 0 }), /\(s\)/);
	assert.match(profile.sentWords(null), /put on the send list/);
});

test("the words after sending say so when the product waits for the shop's delivery set-up", function () {
	// The server's own sentence (delivery_setup.why_it_waits), after the usual words and never in their place.
	const waits = "This shop has no checked delivery set-up for the country it sells in.";
	assert.equal(
		profile.sentWords({ listed: 1, already: 0, waits: waits }),
		"1 change put on the send list. It goes to the store when it is Live and its connection allows sending; until then it waits, and the list says why. " + waits
	);
	assert.match(profile.sentWords({ listed: 0, already: 1, waits: waits }), /Nothing new was added\. This shop has no checked delivery set-up/);
	assert.doesNotMatch(profile.sentWords({ listed: 1, already: 0, waits: null }), /delivery/);
	const skus = "1 of them has no SKU of A Ltd yet and goes with the PIM's code.";
	assert.match(profile.sentWords({ listed: 1, already: 0, waits: waits, skus: skus }), /sells in\. 1 of them has no SKU of A Ltd yet/);
});

test("the missing-categories button is for a Manager, asks first, and says what it listed", function () {
	const added = [];
	const calls = [];
	let shown = null;
	const frm = {
		doc: { name: "PIM-WOO-00002", external_instance: "staging_shop" },
		is_new() { return false; },
		add_custom_button(label, handler, group) { added.push([label, group, handler]); },
	};
	function desk(roles) {
		return {
			session: { user: "someone@example.com" },
			user: { has_role(role) { return roles.includes(role); } },
			confirm(question, yes) { calls.push(question); yes(); },
			call(options) {
				calls.push(options.method);
				options.callback({ message: { listed: 2, already: 0 } });
			},
			msgprint(message) { shown = message; },
		};
	}
	profile.addCategoriesButton(frm, desk(["PIM Editor"]));
	assert.deepEqual(added, []);
	profile.addCategoriesButton(frm, desk(["PIM Manager"]));
	assert.deepEqual(added.map((row) => [row[0], row[1]]), [["Send missing categories", "Publication"]]);
	added[0][2]();
	assert.match(calls[0], /not made twice/);
	assert.equal(calls[1], "cetech_commerce_bridge.woocommerce.publishing.send_missing_categories");
	assert.match(shown.message, /Each goes after the one above it/);
	assert.match(profile.categoryWords({ listed: 0, already: 0 }), /has every category/);
	assert.match(profile.categoryWords({ listed: 0, already: 2 }), /already on the send list/);
});
