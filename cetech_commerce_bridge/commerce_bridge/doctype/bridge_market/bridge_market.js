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
		});
	}
})(typeof globalThis !== "undefined" ? globalThis : this, function () {
	"use strict";

	// Boxes that hold a record of the market's company, and what else such a record must be.
	const OF_THE_COMPANY = {
		order_warehouse: { is_group: 0 },
		stock_warehouses: { is_group: 0 },
		delivery_account: { is_group: 0 },
		tax_account: { is_group: 0 },
		sales_tax_template: { disabled: 0 },
	};
	const PRICE_LISTS = ["store_price_list", "sale_price_list"];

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
		return null;
	}

	// Warehouses Whose Stock the Stores Show is a Table MultiSelect box: its own query filters the
	// warehouses it offers. It has no grid, so a query set "on its rows" would stop the whole form
	// from drawing (Frappe 16.52, met by the check of 30 Nov 2026).
	function mount(frm) {
		Object.keys(OF_THE_COMPANY)
			.concat(PRICE_LISTS)
			.forEach(function (fieldname) {
				frm.set_query(fieldname, function (doc) {
					return { filters: filters(fieldname, doc) };
				});
			});
	}

	return { filters, mount };
});
