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
			onload(frm) {
				api.same_shop_again(frm, root.frappe);
			},
			refresh(frm) {
				api.buttons(frm, root.frappe);
				api.show(frm, root.frappe);
			},
			item(frm) {
				api.show(frm, root.frappe);
			},
			company(frm) {
				api.shop_follows(frm, root.frappe).then(() => api.show(frm, root.frappe));
			},
			warehouse(frm) {
				api.company_follows(frm, root.frappe).then(() => api.show(frm, root.frappe));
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

	// The boxes that offer only what fits: every shop and store, whichever company it belongs to, because
	// staff know the shop and the company follows from it; and Items that can be asked for.
	function filters(fieldname) {
		if (fieldname === "warehouse") {
			return { is_group: 0, disabled: 0, is_rejected_warehouse: 0 };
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
	// Goods that wait to be checked, or are on the road, can be sold to nobody yet: they are said apart.
	function whereWords(places, chosen) {
		const all = (places || []).filter((place) => place.pieces > 0 || place.warehouse === chosen);
		const named = (some) => some.map((place) => translate("{0} at {1}", [number(place.pieces), place.title])).join(", ");
		const shown = all.filter((place) => !place.wait);
		const apart = (wait) => all.filter((place) => place.wait === wait && place.pieces > 0);
		const said = [
			shown.some((place) => place.pieces > 0)
				? translate("Free to sell: {0}.", [named(shown)])
				: translate("None of it is free to sell at any shop or store of this company."),
		];
		if (apart("check").length) said.push(translate("Came and still to be checked: {0}.", [named(apart("check"))]));
		if (apart("road").length) said.push(translate("On the road: {0}.", [named(apart("road"))]));
		return said.join(" ");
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
				return { filters: filters(fieldname) };
			});
		});
	}

	function company_of(frappe, warehouse) {
		return frappe.db.get_value("Warehouse", warehouse, "company").then((r) => ((r && r.message) || {}).company || null);
	}

	// A shop or store belongs to one company: choosing it says which business sells.
	function company_follows(frm, frappe) {
		const shop = frm.doc.warehouse;
		if (!shop) return Promise.resolve();
		return company_of(frappe, shop).then(function (company) {
			if (company && frm.doc.warehouse === shop && frm.doc.company !== company) return frm.set_value("company", company);
			return undefined;
		});
	}

	// A company that somebody chooses by hand leaves no shop of another one in the box above it.
	function shop_follows(frm, frappe) {
		const shop = frm.doc.warehouse;
		if (!shop || !frm.doc.company) return Promise.resolve();
		return company_of(frappe, shop).then(function (company) {
			if (company && frm.doc.warehouse === shop && frm.doc.company !== company) return frm.set_value("warehouse", null);
			return undefined;
		});
	}

	// Most people stand in one shop: a new request starts with the shop of the last one they wrote down.
	// It is only filled in, and any other can be chosen.
	function same_shop_again(frm, frappe) {
		if (!frm.is_new() || frm.doc.warehouse) return Promise.resolve();
		return frappe.db
			.get_list("Bridge Customer Request", {
				filters: { owner: frappe.session.user, external_instance: ["is", "not set"] },
				fields: ["warehouse"],
				order_by: "creation desc",
				limit: 1,
			})
			.then(function (rows) {
				const shop = rows && rows[0] && rows[0].warehouse;
				if (shop && frm.is_new() && !frm.doc.warehouse) return frm.set_value("warehouse", shop);
				return undefined;
			});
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
		company_follows: company_follows,
		fill_from_customer: fill_from_customer,
		filters: filters,
		html: html,
		mount: mount,
		number: number,
		offered: offered,
		same_shop_again: same_shop_again,
		shop_follows: shop_follows,
		show: show,
		whereWords: whereWords,
	};
});
