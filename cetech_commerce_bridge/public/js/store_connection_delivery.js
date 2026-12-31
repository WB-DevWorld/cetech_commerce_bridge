// Copyright (c) 2026, CETECH Ghana
// License: MIT. See license.txt

// On a Store Connection, under Delivery Set-ups: the shop's delivery set-ups in a line each, whether
// each one counts, how many new products wait for one, and a button to add a set-up for a country
// (delivery_setup.py, docs/DELIVERY_SETUP.md). `html` decides what is shown and touches no screen.
// Nothing here prices a delivery or sends anything to a shop.
;(function (root, factory) {
	const api = factory();
	if (typeof module === "object" && module.exports) {
		module.exports = api;
	}
	if (root.frappe && root.frappe.ui && root.frappe.ui.form) {
		root.frappe.ui.form.on("Bridge Store Connection", {
			refresh(frm) {
				api.mount(frm, root.frappe);
			},
		});
	}
})(typeof globalThis !== "undefined" ? globalThis : this, function () {
	"use strict";

	const SETUP = "Bridge Delivery Set-up";
	const BUTTON = "Add a delivery set-up";
	// The group it stands in: with every button on its own, Save stood past the edge of a laptop's screen.
	const GROUP = "Set up";

	function translate(text, args) {
		const words = typeof globalThis.__ === "function" ? globalThis.__(text) : text;
		return String(words).replace(/\{(\d+)\}/g, (whole, index) => (args && index in args ? String(args[index]) : whole));
	}

	function escape(value) {
		return String(value === null || value === undefined ? "" : value)
			.replace(/&/g, "&amp;")
			.replace(/</g, "&lt;")
			.replace(/>/g, "&gt;")
			.replace(/"/g, "&quot;")
			.replace(/'/g, "&#39;");
	}

	function where(row) {
		return row.place ? row.country + ", " + row.place : row.country;
	}

	function choices(row) {
		const count = row.choices === 1 ? translate("1 choice") : translate("{0} choices", [row.choices]);
		return row.pick_up ? count + ", " + translate("with pick-up") : count;
	}

	// The lines of the section, from what the server said when the page was loaded.
	function html(doc) {
		const said = doc && doc.__onload && doc.__onload.delivery;
		if (!said) {
			return "<p>" + escape(translate("Save the connection first. Then its delivery set-ups are listed here.")) + "</p>";
		}
		let out = "";
		if (said.waiting) {
			const words = said.waiting === 1 ? translate("1 product waits for a delivery set-up at this shop.") : translate("{0} products wait for a delivery set-up at this shop.", [said.waiting]);
			out += "<p><strong>" + escape(words) + "</strong> " + escape(translate("They go by themselves once a set-up for the shop's country has been checked.")) + "</p>";
		}
		if (!said.rows.length) {
			out += "<p>" + escape(translate("This shop has no delivery set-up yet.")) + "</p>";
		} else {
			out += "<ul>";
			said.rows.forEach(function (row) {
				out += '<li><a href="/app/' + encodeURIComponent("bridge-delivery-set-up") + "/" + encodeURIComponent(row.name) + '">' + escape(where(row)) + "</a>: " + escape(choices(row)) + ". ";
				out += row.counts ? escape(translate("Checked: it counts.")) : escape(translate("It does not count yet.")) + " " + escape(row.why_not || "");
				out += "</li>";
			});
			out += "</ul>";
		}
		if (said.hold && !said.set_up) {
			const place = said.countries && said.countries.length ? said.countries.join(", ") : translate("any country");
			out += "<p>" + escape(translate("New products are held until a set-up for {0} has been checked.", [place])) + "</p>";
		}
		out += '<p class="text-muted">' + escape(translate("A set-up writes down, in words, what the shop offers. The delivery system keeps the areas, the prices and the rules.")) + "</p>";
		return out;
	}

	function may_add(frappe) {
		return frappe.session.user === "Administrator" || frappe.user.has_role("PIM Manager") || frappe.user.has_role("System Manager");
	}

	function mount(frm, frappe) {
		const control = frm.fields_dict && frm.fields_dict.delivery_setups;
		if (control && control.$wrapper) {
			control.$wrapper.html(html(frm.doc));
		}
		if (!frm.doc || frm.doc.__islocal || !may_add(frappe)) {
			return;
		}
		frm.add_custom_button(translate(BUTTON), function () {
			const said = (frm.doc.__onload && frm.doc.__onload.delivery) || {};
			const values = { external_instance: frm.doc.external_instance };
			if (said.countries && said.countries.length === 1) {
				values.country = said.countries[0];
			}
			frappe.new_doc(SETUP, values);
		}, translate(GROUP));
	}

	return { BUTTON: BUTTON, html: html, may_add: may_add, mount: mount };
});
