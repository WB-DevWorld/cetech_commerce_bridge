// Copyright (c) 2026, CETECH Ghana
// License: MIT. See license.txt

// What a customer asked for and could not get. Once an Item and a company are chosen, the form says
// where the Item is free to sell, and what customers already wait for and what is asked for or on
// order, so that the person can answer the customer before saving. The buttons Customer Told and
// Close Without Goods call customer_requests.py, which checks again who may do what. A line an online
// shop answers for itself has The Shop Has Told Them in place of Customer Told, and it is not the
// coloured button: nobody here has to ring anyone for it. `offered`, `whereWords`, `askedWords` and
// `filters` decide everything and touch no screen.
(function (root, factory) {
	const api = factory();
	if (typeof module === "object" && module.exports) {
		module.exports = api;
	}
	if (root.frappe && root.frappe.ui && root.frappe.ui.form) {
		root.frappe.ui.form.on("Bridge Customer Request", {
			setup(frm) {
				api.mount(frm);
			},
			refresh(frm) {
				api.hint(frm, root.frappe);
				api.buttons(frm, root.frappe);
				api.show(frm, root.frappe);
			},
			item(frm) {
				api.show(frm, root.frappe);
			},
			company(frm) {
				api.show(frm, root.frappe);
			},
			warehouse(frm) {
				api.show(frm, root.frappe);
			},
			customer(frm) {
				api.fill_from_customer(frm, root.frappe);
			},
		});
	}
})(typeof globalThis !== "undefined" ? globalThis : this, function () {
	"use strict";

	const METHOD = "cetech_commerce_bridge.customer_requests.";
	const TOLD = "Customer Told";
	const SHOP_TOLD = "The Shop Has Told Them";
	const CLOSE = "Close Without Goods";
	const TO_TELL = ["In stock, tell the customer", "Arrived, tell the customer"];
	const SHOP_TELLS = ["In stock, the shop tells its customers", "Arrived, the shop tells its customers"];
	const FINISHED = ["Customer told", "Closed without goods"];

	function translate(text, args) {
		if (typeof globalThis.__ === "function") {
			return globalThis.__(text, args);
		}
		return text.replace(/\{(\d+)\}/g, (whole, index) => (args && index in args ? String(args[index]) : whole));
	}

	function esc(text) {
		return String(text === undefined || text === null ? "" : text)
			.replace(/&/g, "&amp;")
			.replace(/</g, "&lt;")
			.replace(/>/g, "&gt;")
			.replace(/"/g, "&quot;");
	}

	// 3, not 3.0; 2.5 stays.
	function number(value) {
		return String(Math.round((Number(value) || 0) * 1000) / 1000);
	}

	// The boxes that offer only what fits: shops and stores of the company, Items that can be asked for.
	function filters(fieldname, doc) {
		if (fieldname === "warehouse") {
			return { company: doc.company || "", is_group: 0, disabled: 0, is_rejected_warehouse: 0 };
		}
		if (fieldname === "item") {
			return { disabled: 0, has_variants: 0 };
		}
		return null;
	}

	// The buttons for where the request stands: the first is the usual one.
	function offered(doc) {
		if (!doc || doc.__islocal || FINISHED.includes(doc.status)) return [];
		if (SHOP_TELLS.includes(doc.status)) return [SHOP_TOLD, CLOSE];
		return TO_TELL.includes(doc.status) ? [TOLD, CLOSE] : [CLOSE];
	}

	// "Free to sell: 3 at Stores, 0 at Front Shop." The chosen shop is always named, the others when they hold some.
	function whereWords(places, chosen) {
		const shown = (places || []).filter((place) => place.pieces > 0 || place.warehouse === chosen);
		if (!shown.some((place) => place.pieces > 0)) {
			return translate("None of it is free to sell at any shop or store of this company.");
		}
		return translate("Free to sell: {0}.", [
			shown.map((place) => translate("{0} at {1}", [number(place.pieces), place.title])).join(", "),
		]);
	}

	// What customers already wait for, and what is asked for or on order.
	function askedWords(asked) {
		const said = [];
		if (!asked) return said;
		if (asked.customers === 1) {
			said.push(translate("1 customer already waits for {0}.", [number(asked.waiting)]));
		} else if (asked.customers > 1) {
			said.push(translate("{0} customers already wait for {1}.", [asked.customers, number(asked.waiting)]));
		}
		if (asked.on_draft > 0) said.push(translate("On a draft Material Request: {0}.", [number(asked.on_draft)]));
		if (asked.coming > 0) said.push(translate("Asked for or on order in ERPNext: {0}.", [number(asked.coming)]));
		if (!said.length) said.push(translate("Nobody else waits for it, and none is asked for or on order."));
		return said;
	}

	function html(places, asked, chosen) {
		return (
			'<div class="text-muted small" aria-live="polite"><p>' +
			esc(whereWords(places, chosen)) +
			"</p><p>" +
			esc(askedWords(asked).join(" ")) +
			"</p></div>"
		);
	}

	function mount(frm) {
		["warehouse", "item"].forEach(function (fieldname) {
			frm.set_query(fieldname, function () {
				return { filters: filters(fieldname, frm.doc) };
			});
		});
	}

	// The words under What the Customer Asked For while no Item is chosen. The form's own words offer
	// the way to the PIM, where a product is added. A person who may not add one met "Not permitted"
	// behind that link (a sales login on the practice system, 26 Dec 2026), so they read who adds it
	// and are offered no link. None when the form's own words are right for this person.
	function hintWords(mayAdd) {
		if (mayAdd) return null;
		return translate(
			"A product that is new to us has to be added before it can be bought. Somebody with the PIM Editor role adds it. Then choose its Item here and save: the request then goes on a Material Request by itself."
		);
	}

	// As the request's own page decides it (guided/requests.py, _may_add_products).
	function mayAddProducts(frappe) {
		const can = frappe && frappe.model && frappe.model.can_create;
		return Boolean(can && can("PIM Product Model") && can("PIM Check In"));
	}

	function hint(frm, frappe) {
		const words = hintWords(mayAddProducts(frappe));
		if (!words || !frm.fields_dict || !frm.fields_dict.new_product_hint) return;
		frm.set_df_property("new_product_hint", "options", '<p class="text-muted small">' + esc(words) + "</p>");
	}

	function box(frm) {
		const field = frm.fields_dict && frm.fields_dict.where_it_is;
		return field && field.$wrapper;
	}

	// Asked afresh whenever the Item, the company or the shop changes. An answer to an older question is dropped.
	function show(frm, frappe) {
		const wrapper = box(frm);
		if (!wrapper) return;
		const doc = frm.doc;
		frm.cetech_asked = (frm.cetech_asked || 0) + 1;
		const ticket = frm.cetech_asked;
		if (!doc.item || !doc.company || FINISHED.includes(doc.status)) {
			wrapper.html("");
			return;
		}
		const args = { item: doc.item, company: doc.company };
		const ask = (method) =>
			new Promise(function (resolve) {
				frappe.call({ method: METHOD + method, args: args, callback: (r) => resolve(r.message), error: () => resolve(null) });
			});
		Promise.all([ask("where_is_it"), ask("already_asked_for")]).then(function (answers) {
			if (ticket !== frm.cetech_asked) return;
			wrapper.html(answers[0] ? html(answers[0], answers[1], doc.warehouse) : "");
		});
	}

	function buttons(frm, frappe) {
		const labels = offered(frm.doc);
		if (labels.includes(TOLD)) {
			frm.add_custom_button(translate("Customer Told"), function () {
				press(frm, frappe, "customer_told", { name: frm.doc.name });
			}).addClass("btn-primary");
		}
		if (labels.includes(SHOP_TOLD)) {
			// Not the coloured button: the shop says so itself, and this is only for when it never does.
			frm.add_custom_button(translate("The Shop Has Told Them"), function () {
				frappe.confirm(
					translate("The shop tells its own customers and then says so here by itself. Press this only when the shop has told them and the line still waits. Has the shop told its customers?"),
					() => press(frm, frappe, "customer_told", { name: frm.doc.name })
				);
			});
		}
		if (labels.includes(CLOSE)) {
			frm.add_custom_button(translate("Close Without Goods"), function () {
				frappe.prompt(
					[
						{
							fieldname: "why",
							fieldtype: "Small Text",
							label: translate("Why is it closed?"),
							description: translate("What it added to a draft Material Request is taken off. A submitted one is not changed."),
							reqd: 1,
						},
					],
					(values) => press(frm, frappe, "close_without_goods", { name: frm.doc.name, why: values.why }),
					translate("Close Without Goods")
				);
			});
		}
	}

	// The server's own words are shown only once it has answered.
	function press(frm, frappe, method, args) {
		frappe.call({
			method: METHOD + method,
			args: args,
			freeze: true,
			callback: function (r) {
				const said = r.message && r.message.said;
				if (said) frappe.msgprint(said);
				frm.reload_doc();
			},
		});
	}

	// A known customer's name, phone and email, where the boxes are still empty.
	function fill_from_customer(frm, frappe) {
		if (!frm.doc.customer) return;
		frappe.db.get_value("Customer", frm.doc.customer, ["customer_name", "mobile_no", "email_id"]).then(function (r) {
			const found = (r && r.message) || {};
			[
				["customer_name", found.customer_name],
				["phone", found.mobile_no],
				["email", found.email_id],
			].forEach(function (pair) {
				if (pair[1] && !frm.doc[pair[0]]) frm.set_value(pair[0], pair[1]);
			});
		});
	}

	return {
		TOLD: TOLD,
		SHOP_TOLD: SHOP_TOLD,
		CLOSE: CLOSE,
		askedWords: askedWords,
		buttons: buttons,
		fill_from_customer: fill_from_customer,
		filters: filters,
		hint: hint,
		hintWords: hintWords,
		html: html,
		mayAddProducts: mayAddProducts,
		mount: mount,
		number: number,
		offered: offered,
		show: show,
		whereWords: whereWords,
	};
});
