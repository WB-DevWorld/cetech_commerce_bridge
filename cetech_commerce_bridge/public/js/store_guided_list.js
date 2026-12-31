// Copyright (c) 2026, CETECH Ghana
// License: MIT. See license.txt

// The list of buying, receiving or bills somebody works through (guided/buying.py), kept from the row
// that was pressed on the first page of Orders and Shops to the last form of that piece of work:
//
//   on the form        "Return to Goods to receive" names the list, and once the work is done the next
//                      one of it is one press away
//   on the first page  whoever returns is back at that list, not at the top of a long page
//
// Kept for this browser tab only. It decides nothing: which work waits, and whose it is, the server says.
// An order's documents have the same from store_guided_orders.js.
;(function (root, factory) {
	const node = typeof module === "object" && module.exports;
	const api = factory(root, node ? require("./store_guided_requests.js") : root.storeGuidedRequests);
	if (node) module.exports = api;
	root.storeGuidedList = api;
})(typeof globalThis !== "undefined" ? globalThis : this, function (root, shared) {
	"use strict";

	const { esc, t } = shared || {};
	const KEPT = "cetech-buying-list";
	const NEXT_IN = "cetech_commerce_bridge.guided.buying.next_in";
	// The fields by which one document says which other it was made from.
	const LINKS = ["purchase_receipt", "purchase_order", "material_request", "request_for_quotation", "supplier_quotation", "reference_purchase_receipt", "reference_name", "s_warehouse"];
	// What a list is about, and what comes after a submitted document. The same kind of work on the same
	// goods goes first: whoever counted them puts them on the shelf. Another kind waits on its own list.
	const WORK_OF_LIST = { receive: "goods", shelf: "goods", bring: "goods", bills: "bills", pay: "paying" };
	const WORK_AFTER = { "Purchase Order": "goods", "Purchase Receipt": "goods", "Stock Entry": "goods", "Purchase Invoice": "paying", "Payment Entry": "paying" };

	function store() {
		try {
			return root.sessionStorage || null;
		} catch (error) {
			return null;
		}
	}

	function kept() {
		const place = store();
		try {
			return (place && JSON.parse(place.getItem(KEPT) || "null")) || null;
		} catch (error) {
			return null;
		}
	}

	function keep(value) {
		const place = store();
		if (!place) return;
		try {
			place.setItem(KEPT, JSON.stringify(value));
		} catch (error) {
			// A full or closed store: the way back then leads to the top of the first page.
		}
	}

	// ---- On the first page --------------------------------------------------------------------

	function remember(row) {
		const group = row.closest("[data-buying]");
		const rows = Array.from(group.querySelectorAll("[data-record]")).map((one) => one.dataset.record);
		keep({ key: group.dataset.buying, title: group.dataset.title, record: row.dataset.record, following: rows.slice(rows.indexOf(row.dataset.record) + 1), made: [] });
	}

	function listen(el) {
		el.addEventListener(
			"click",
			function (event) {
				const row = event.target.closest("[data-buying] [data-record]");
				if (row && el.contains(row)) remember(row);
			},
			true
		);
	}

	// Whoever came back by the form's own way is at the list again: at the row they had, or at its first.
	function backAtList(el) {
		const list = kept();
		if (!list || !list.returns) return;
		keep(Object.assign(list, { returns: false }));
		const rows = Array.from(el.querySelectorAll('[data-buying="' + list.key + '"] [data-record]'));
		const row = rows.find((one) => one.dataset.record === list.record) || rows[0];
		if (!row) return;
		row.scrollIntoView({ block: "center" });
		row.focus({ preventScroll: true });
	}

	// ---- On a form ------------------------------------------------------------------------------

	// The list this document belongs to, or null: it is the record that was pressed, or was made from it,
	// or from a document that was. A form somebody reaches another way has no list.
	function of(doc) {
		const list = kept();
		if (!list) return null;
		const names = new Set([doc.name, doc.return_against]);
		(doc.items || []).concat(doc.references || []).forEach((row) => LINKS.forEach((field) => names.add(row[field])));
		if (![list.record].concat(list.made).some((name) => name && names.has(name))) return null;
		if (doc.name !== list.record && !doc.__islocal && !list.made.includes(doc.name)) {
			list.made.push(doc.name);
			keep(list);
		}
		return list;
	}

	// The form's ways back: a request behind it keeps its own, and the list stands beside it. Once nothing
	// more waits in the list it is no longer on the page, so the way back names the page.
	function wayBack(list, empty) {
		return { go: "", label: empty ? t("Return to Orders and Shops") : t("Return to {0}", [list.title]), list: true };
	}

	function returning() {
		const list = kept();
		if (list) keep(Object.assign(list, { returns: true }));
	}

	// Asked once the document is submitted and the box stands, so that nobody waits for it.
	function askNext(frm, frappe, list) {
		if (!list || frm.doc.docstatus !== 1) return Promise.resolve(null);
		const args = { group: list.key, record: list.record, following: JSON.stringify(list.following), made: frm.doc.name === list.record ? 0 : 1 };
		return Promise.resolve(frappe.call({ method: NEXT_IN, args: args })).then((response) => (response && response.message) || null);
	}

	// Whether what is still to do on these goods comes before the next one of the list.
	function ownFirst(frm, list, action) {
		return Boolean(action) && (WORK_AFTER[frm.doctype] || "buying") === (WORK_OF_LIST[list.key] || "buying");
	}

	function nextHtml(answer, dark) {
		const next = answer.next;
		if (!next) return '<p class="cb-muted">' + esc(t("{0}: nothing more waits there.", [answer.title])) + "</p>";
		return (
			'<div class="cb-guide-ways"><button type="button" class="btn btn-sm ' +
			(dark ? "btn-primary" : "btn-default") +
			'" data-rq="following">' +
			esc(t("Next: {0}", [next.title])) +
			'</button></div><p class="cb-muted">' +
			esc([next.line, answer.left === 1 ? t("The last one in {0}.", [answer.title]) : t("{0} more wait in {1}.", [answer.left, answer.title])].filter(Boolean).join(" · ")) +
			"</p>"
		);
	}

	// The next one is the work now. What was kept before is given back, for when it cannot be opened.
	function goOn(next) {
		const before = kept();
		const left = before.following;
		keep(Object.assign({}, before, { record: next.record, following: left.slice(left.indexOf(next.record) + 1), made: [] }));
		return () => keep(before);
	}

	return {
		askNext: askNext,
		backAtList: backAtList,
		goOn: goOn,
		listen: listen,
		nextHtml: nextHtml,
		of: of,
		ownFirst: ownFirst,
		returning: returning,
		wayBack: wayBack,
	};
});
