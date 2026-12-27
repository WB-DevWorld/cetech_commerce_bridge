// Copyright (c) 2026, CETECH Ghana
// License: MIT. See license.txt

// The window that counts goods from the order that needs them (guided/counting.py, which decides everything:
// what is asked for, where a cost comes from, what cannot be right, and how ERPNext books it). Loaded by
// store_guided_orders.js at the press, because most pages and forms never need it.
(function (root, factory) {
	const node = typeof module === "object" && module.exports;
	const api = factory(node ? require("./store_guided_requests.js") : root.storeGuidedRequests);
	if (node) module.exports = api;
	root.storeGuidedCount = api;
})(typeof globalThis !== "undefined" ? globalThis : this, function (shared) {
	"use strict";

	const { esc, muted, t } = shared || {};
	const METHOD = "cetech_commerce_bridge.guided.counting.";

	// The boxes of the window: for each product what the order needs and what the books say, then the count,
	// and its cost only where ERPNext has none to keep.
	function fields(found) {
		const boxes = [];
		found.lines.forEach(function (line, at) {
			const words = [t("This order needs {0}. By the books {1} has {2}.", [line.needs, line.warehouse, line.books]), line.after].filter(Boolean).join(" ");
			boxes.push(
				{ fieldtype: "Section Break", fieldname: "part_" + at, hide_border: at ? 0 : 1 },
				{ fieldtype: "HTML", fieldname: "about_" + at, options: "<p><strong>" + esc(line.title) + "</strong> " + esc(line.item) + "<br>" + muted(words) + "</p>" }
			);
			if (line.numbered) {
				boxes.push({
					fieldtype: "HTML",
					fieldname: "own_" + at,
					options: "<p>" + esc(t("It has serial numbers or batches: count it with ERPNext's own Stock Reconciliation, which asks for them.")) + "</p>",
				});
				return;
			}
			boxes.push(
				{
					fieldtype: "Float",
					fieldname: "qty_" + at,
					label: t("How many are in the store now?"),
					description: esc(all(line.uom)),
				},
				{ fieldtype: "Column Break", fieldname: "beside_" + at }
			);
			boxes.push(
				line.keeps_cost
					? { fieldtype: "HTML", fieldname: "keeps_" + at, options: "<p>" + muted(t("What one costs: {0}. {1}", [money(line.cost, found.currency), line.cost_words])) + "</p>" }
					: {
							fieldtype: "Float",
							precision: 2,
							fieldname: "cost_" + at,
							label: t("What did one cost us, in {0}?", [found.currency]),
							default: line.cost || undefined,
							description: esc(line.cost_words),
					  }
			);
		});
		return boxes;
	}

	// ERPNext's word for a single piece says nothing to somebody at a shelf.
	function all(uom) {
		return ["Nos", "Unit", ""].includes(uom || "")
			? t("All of them, also those for this order and those set aside for others.")
			: t("All of them, in {0}, also those for this order and those set aside for others.", [uom]);
	}

	function money(amount, currency) {
		return currency + " " + Number(amount || 0).toFixed(2);
	}

	// What was typed, for the server: a product whose count was left empty is not counted.
	function counted(found, values) {
		return found.lines
			.map((line, at) => ({ item: line.item, warehouse: line.warehouse, books: line.books, qty: values["qty_" + at], cost: values["cost_" + at] }))
			.filter((row, at) => !found.lines[at].numbered && row.qty !== undefined && row.qty !== null && row.qty !== "");
	}

	function open(button, context) {
		const frappe = context.frappe;
		return frappe.call({
			method: METHOD + "to_count",
			args: { sales_order: button.sales_order },
			freeze: true,
			callback: (response) => response && response.message && show(response.message, context),
		});
	}

	function show(found, context) {
		const frappe = context.frappe;
		const some = found.lines.some((line) => !line.numbered);
		const dialog = new frappe.ui.Dialog({
			title: t("Count the goods of this order"),
			fields: fields(found),
			primary_action_label: some ? t("Book what I counted") : t("Close"),
			primary_action: function () {
				if (!some) return dialog.hide();
				const lines = counted(found, dialog.get_values(true) || {});
				if (!lines.length) {
					return frappe.show_alert({ message: t("Type how many are in the store. Nothing was booked."), indicator: "orange" });
				}
				// What is refused is said over the window, and what was typed stays.
				frappe.call({
					method: METHOD + "count",
					args: { sales_order: found.sales_order, lines: JSON.stringify(lines) },
					freeze: true,
					callback: function (response) {
						const answer = response && response.message;
						if (!answer) return;
						dialog.hide();
						frappe.show_alert({ message: esc(answer.said), indicator: "green" }, 10);
						if (context.reload) context.reload();
					},
				});
			},
		});
		// Straight to the count: the words that stand above it kept Frappe from finding the first box.
		const first = found.lines.findIndex((line) => !line.numbered);
		dialog.on_page_show = () => some && dialog.get_field("qty_" + first).set_focus();
		dialog.show();
		return dialog;
	}

	return { open, fields, counted };
});
