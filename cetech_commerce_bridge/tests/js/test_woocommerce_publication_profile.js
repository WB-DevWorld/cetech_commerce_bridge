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
