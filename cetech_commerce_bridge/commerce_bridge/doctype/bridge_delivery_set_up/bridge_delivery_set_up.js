// Copyright (c) 2026, CETECH Ghana
// License: MIT. See license.txt

// The page of one delivery set-up: a line that says whether it counts and what is still to do, the
// button that reads a Medusa shop's choices, and the button I have checked this set-up
// (delivery_setup.py, medusa/delivery_choices.py). `describe` decides all of it and touches no screen.
(function (root, factory) {
	const api = factory();
	if (typeof module === "object" && module.exports) {
		module.exports = api;
	}
	if (root.frappe && root.frappe.ui && root.frappe.ui.form) {
		root.frappe.ui.form.on("Bridge Delivery Set-up", {
			refresh(frm) {
				api.mount(frm, root.frappe);
			},
		});
	}
})(typeof globalThis !== "undefined" ? globalThis : this, function () {
	"use strict";

	const CONFIRM = "cetech_commerce_bridge.delivery_setup.confirm";
	const READ = "cetech_commerce_bridge.medusa.delivery_choices.read_choices";
	const CHECKED = "I have checked this set-up";
	const READ_BUTTON = "Read the delivery choices from the shop";
	const BY_MEDUSA = "The shop's own delivery choices (Medusa)";
	const BY_ENGINE = "The Delivery Engine at the shop";

	const NO_PRICES = "Nothing here prices a delivery: the delivery system keeps the areas, the prices and the rules.";
	const BY_HAND_WORDS = "Type the choices by hand, as the customer reads them at the shop.";
	const ENGINE_WORDS = "The Delivery Engine has no address to read its choices from yet, so type them by hand, as the customer reads them at the shop.";
	const MEDUSA_WORDS = "Read the delivery choices from the shop fills in their names. The promise in words is typed by a person.";

	function translate(text, args) {
		const words = typeof globalThis.__ === "function" ? globalThis.__(text) : text;
		return String(words).replace(/\{(\d+)\}/g, (whole, index) => (args && index in args ? String(args[index]) : whole));
	}

	function may_manage(frappe) {
		return frappe.session.user === "Administrator" || frappe.user.has_role("PIM Manager") || frappe.user.has_role("System Manager");
	}

	// {text, colour, buttons}: what the page says and offers for this set-up.
	function describe(doc, manages) {
		const said = (doc && doc.__onload) || {};
		const saved = Boolean(doc && !doc.__islocal && !doc.__unsaved);
		const lines = [];
		let colour = "blue";
		if (!doc || doc.__islocal) {
			lines.push(translate("Choose the store and the country, add the choices, and save. The set-up counts once a person has checked it."));
		} else if (said.counts) {
			colour = "green";
			lines.push(translate("This set-up counts: it is enabled, holds a choice and was checked by a person."));
		} else {
			colour = "orange";
			lines.push(translate("This set-up does not count yet.") + " " + (said.why_not || ""));
		}
		if (doc && doc.managed_by === BY_MEDUSA) {
			lines.push(translate(MEDUSA_WORDS));
		} else if (doc && doc.managed_by === BY_ENGINE) {
			lines.push(translate(ENGINE_WORDS));
		} else {
			lines.push(translate(BY_HAND_WORDS));
		}
		lines.push(translate(NO_PRICES));
		const buttons = [];
		if (manages && saved) {
			if (said.store_kind === "medusa") buttons.push("read");
			if (!(doc.confirmed_by && doc.confirmed_on) && (doc.choices || []).length) buttons.push("check");
		}
		return { text: lines.join(" "), colour: colour, buttons: buttons };
	}

	function mount(frm, frappe) {
		const view = describe(frm.doc, may_manage(frappe));
		frm.set_intro(view.text, view.colour);
		if (view.buttons.includes("read")) {
			frm.add_custom_button(translate(READ_BUTTON), function () {
				frappe.call({
					method: READ,
					args: { name: frm.doc.name },
					freeze: true,
					callback(response) {
						const answer = response.message || {};
						frappe.msgprint({ title: translate(READ_BUTTON), message: answer.message || "", indicator: answer.changed ? "blue" : "orange" });
						frm.reload_doc();
					},
				});
			});
		}
		if (view.buttons.includes("check")) {
			frm.add_custom_button(translate(CHECKED), function () {
				frappe.confirm(
					translate("Have you read each choice and its promise, and is this what the shop offers its customers here? Products that waited for this set-up then go to the shop by themselves."),
					function () {
						frappe.call({
							method: CONFIRM,
							args: { name: frm.doc.name },
							freeze: true,
							callback() {
								frm.reload_doc();
							},
						});
					}
				);
			}).addClass("btn-primary");
		}
	}

	return { CHECKED: CHECKED, READ_BUTTON: READ_BUTTON, describe: describe, may_manage: may_manage, mount: mount };
});
