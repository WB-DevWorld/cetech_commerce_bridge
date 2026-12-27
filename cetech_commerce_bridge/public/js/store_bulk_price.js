// Copyright (c) 2026, CETECH Ghana
// License: MIT. See license.txt

// Over a Pricing Rule that ends at a quantity after which no other price follows: ERPNext then charges
// the full price again for every piece. The line says so, and one press lets the price go on
// (bulk_prices.py). A rule that something follows, or that has no end, shows nothing.
;(function (root, factory) {
	const api = factory();
	if (typeof module === "object" && module.exports) module.exports = api;
	if (root.frappe && root.frappe.ui) api.wire(root);
})(typeof globalThis !== "undefined" ? globalThis : this, function () {
	"use strict";

	const AT = "cetech_commerce_bridge.bulk_prices.";

	// Asked of the server only where the form as it stands could be such a rule.
	function mayEnd(doc) {
		return Boolean(!doc.__islocal && doc.selling && !doc.disable && doc.apply_on === "Item Code" && Number(doc.max_qty) > 0);
	}

	async function show(root, frm) {
		const { frappe, __ } = root;
		if (!mayEnd(frm.doc)) return false;
		const rule = frm.doc.name;
		const { message } = await frappe.call(AT + "above", { rule });
		if (!message || frm.doc.name !== rule) return false;
		const { ends, start, may } = message;
		const said = __("From {0} pieces every piece costs the full price again, at the till and at the desk, because this price ends at {1}.", [start, ends]);
		if (!may) {
			frm.set_intro(`${said} ${__("If more may be bought at this price, leave Max Qty empty.")}`, "orange");
			return true;
		}
		frm.set_intro(`${said} ${__("If {0} or more may be bought at this price, let it go on.", [start])}`, "orange");
		frm.add_custom_button(__("Let this price go on above {0}", [ends]), () => goOn(root, frm, start));
		return true;
	}

	async function goOn(root, frm, start) {
		const { frappe, __ } = root;
		const { message } = await frappe.call({ method: AT + "go_on", args: { rule: frm.doc.name }, freeze: true });
		if (!message) return;
		frappe.show_alert({ message: __("{0} pieces and more now keep this price.", [start]), indicator: "green" });
		frm.reload_doc();
	}

	function wire(root) {
		root.frappe.ui.form.on("Pricing Rule", { refresh: (frm) => void show(root, frm) });
	}

	return { goOn, mayEnd, show, wire };
});
