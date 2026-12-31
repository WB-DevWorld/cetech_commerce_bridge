// Copyright (c) 2026, CETECH Ghana
// License: MIT. See license.txt

// A market's form offers only what fits it: warehouses, accounts and the tax template of its
// company, and selling price lists in its currency. The server checks the same when it is saved.

(function (root, factory) {
	const api = factory();
	if (typeof module === "object" && module.exports) {
		module.exports = api;
	}
	if (root.frappe && root.frappe.ui && root.frappe.ui.form) {
		root.frappe.ui.form.on("Bridge Market", {
			setup(frm) {
				api.mount(frm);
			},
			// Not onload: Frappe 16 fills a new record's defaults after onload (seen on screen, 30 Nov).
			refresh(frm) {
				api.mount_languages(frm, root.frappe);
				api.start_currency_empty(frm);
				api.say_who_changes_it(frm);
			},
			order_company(frm) {
				api.forget_offers(frm);
			},
		});
	}
})(typeof globalThis !== "undefined" ? globalThis : this, function () {
	"use strict";

	// Boxes that hold a record of the market's company, and what else such a record must be.
	const OF_THE_COMPANY = {
		order_warehouse: { is_group: 0 },
		stock_warehouses: { is_group: 0 },
		delivery_account: { is_group: 0 },
		fee_account: { is_group: 0 },
		tax_account: { is_group: 0 },
		sales_tax_template: { disabled: 0 },
	};
	const PRICE_LISTS = ["store_price_list", "sale_price_list"];
	// What an Item for a Charge on Its Own must be.
	const A_SERVICE = { is_stock_item: 0, is_sales_item: 1, disabled: 0, has_variants: 0 };

	// The filters for one box of the market's form, from what the form holds now.
	function filters(fieldname, doc) {
		if (fieldname in OF_THE_COMPANY) {
			return { company: doc.order_company || "", ...OF_THE_COMPANY[fieldname] };
		}
		if (PRICE_LISTS.includes(fieldname)) {
			const lists = { selling: 1, enabled: 1 };
			if (doc.currency) lists.currency = doc.currency;
			return lists;
		}
		if (fieldname === "fee_item") return { ...A_SERVICE };
		return null;
	}

	// Warehouses Whose Stock the Stores Show is a Table MultiSelect box: its own query filters the
	// warehouses it offers. It has no grid, so a query set "on its rows" would stop the whole form
	// from drawing (Frappe 16.52, met by the check of 30 Nov 2026).
	function mount(frm) {
		Object.keys(OF_THE_COMPANY)
			.concat(PRICE_LISTS, "fee_item")
			.forEach(function (fieldname) {
				frm.set_query(fieldname, function (doc) {
					return { filters: filters(fieldname, doc) };
				});
			});
	}

	// A new market's Currency starts empty, so that a person chooses it. Frappe fills a box named
	// currency with the site's own default currency (INR on a laptop site, met by the staff guide's
	// walk of 30 Nov 2026), which is easy to keep by mistake.
	function startsEmpty(doc, siteCurrency) {
		return Boolean(doc && doc.__islocal && doc.currency && doc.currency === siteCurrency);
	}

	// Once for each new market: a person who then chooses the site's currency on purpose keeps it.
	function start_currency_empty(frm) {
		const frappe = globalThis.frappe;
		if (!frm.doc || frm.__currency_started_for === frm.doc.name) {
			return;
		}
		frm.__currency_started_for = frm.doc.name;
		const siteCurrency = frappe.defaults && frappe.defaults.get_user_default("currency");
		if (startsEmpty(frm.doc, siteCurrency)) {
			frm.set_value("currency", "");
		}
	}

	// The language by its name. The record keeps Frappe's code (en, fr), which only identifies;
	// the re-run of 4 Dec 2026 (M.23) read "en" and "fr" on screen.
	const LANGUAGES = [
		{ value: "en", label: "English" },
		{ value: "fr", label: "French" },
	];

	function languageName(code) {
		const found = LANGUAGES.find((language) => language.value === code);
		return found ? translate(found.label) : code || "";
	}

	// The box offers the names, and shows the name where it may not be changed.
	function mount_languages(frm, frappe) {
		if (frm && typeof frm.set_df_property === "function") {
			frm.set_df_property(
				"language",
				"options",
				LANGUAGES.map((language) => ({ value: language.value, label: translate(language.label) }))
			);
		}
		const fields = frappe && frappe.meta && frappe.meta.docfield_map && frappe.meta.docfield_map["Bridge Market"];
		if (fields && fields.language && !fields.language.formatter) {
			fields.language.formatter = function (value) {
				return languageName(value);
			};
		}
	}

	// For a reader who may not change the market (a PIM Manager, a Sales Manager), the page says
	// why its boxes cannot be changed and whom to ask (the re-run of 4 Dec 2026, M.10).
	const READ_ONLY = "Only a System Manager changes a market. If something here should change, ask one.";

	function say_who_changes_it(frm) {
		if (!frm.is_new() && !(frm.perm && frm.perm[0] && frm.perm[0].write)) {
			frm.set_intro(translate(READ_ONLY), "blue");
		}
	}

	// After Company for Orders changes, the boxes of the company's records forget what they offered
	// before: Frappe shows a box's last offers at once, before asking again (the re-run of 4 Dec
	// 2026, M.3: the old company's warehouses, the first time the box opened).
	function forget_offers(frm) {
		Object.keys(OF_THE_COMPANY).forEach(function (fieldname) {
			const field = frm.fields_dict && frm.fields_dict[fieldname];
			if (field && field.$input) {
				field.$input.cache = {};
			}
		});
	}

	function translate(text) {
		return typeof globalThis.__ === "function" ? globalThis.__(text) : text;
	}

	return {
		filters,
		mount,
		startsEmpty,
		start_currency_empty,
		LANGUAGES,
		languageName,
		mount_languages,
		READ_ONLY,
		say_who_changes_it,
		forget_offers,
	};
});
