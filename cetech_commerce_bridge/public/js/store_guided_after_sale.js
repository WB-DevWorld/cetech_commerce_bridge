// Copyright (c) 2026, CETECH Ghana
// License: MIT. See license.txt

// A customer comes back about an order (guided/after_sale.py, which decides what is asked for, for whom,
// and what follows): the window that writes down what the customer wants, on the order's own page and over
// its Sales Order and Delivery Note. And, on a return of goods, the window that keeps the broken ones off
// the shelf. Nothing here is a rule: the server checks what was typed again.
;(function (root, factory) {
	const node = typeof module === "object" && module.exports;
	const api = factory(root, node ? require("./store_guided_requests.js") : root.storeGuidedRequests);
	if (node) module.exports = api;
	root.storeGuidedAfterSale = api;
})(typeof globalThis !== "undefined" ? globalThis : this, function (root, shared) {
	"use strict";

	const { esc, t } = shared || {};
	const METHOD = "cetech_commerce_bridge.guided.after_sale.";
	// For these the customer names goods: which, and how many.
	const NAMES_GOODS = ["money", "same", "other", "warranty"];
	// What a broken piece's row takes from the row it was counted in.
	const SAME = [
		"item_code", "item_name", "description", "item_group", "uom", "stock_uom", "conversion_factor", "rate", "price_list_rate",
		"margin_type", "margin_rate_or_amount", "discount_percentage", "discount_amount", "item_tax_template", "expense_account",
		"cost_center", "against_sales_order", "so_detail", "against_sales_invoice", "si_detail", "dn_detail", "batch_no",
		"use_serial_batch_fields", "allow_zero_valuation_rate",
	];

	function numbers() {
		return root.storeGuidedNumbers || { numbersOf: () => [], titleOf: (row) => row.item_name || row.item_code };
	}

	function titleOf(line) {
		return line.title + " (" + t("{0} with the customer", [line.pieces]) + ")";
	}

	function choiceOf(asks, key) {
		return (asks.wants || []).find((one) => one.key === key) || null;
	}

	// One product of which one piece went out needs no count typed. `follow` shows these boxes and hides them:
	// with Frappe's depends_on, the window writes every box afresh a tenth of a second after one was left, and
	// whoever types on at once loses their first letters.
	function countFields(asks) {
		const lines = asks.lines || [];
		const only = lines.length === 1 && Number(lines[0].pieces) === 1;
		return lines.map((line, index) => ({
			fieldtype: "Float",
			fieldname: "line_" + index,
			label: esc(t("How many: {0}", [titleOf(line)])),
			default: only ? 1 : 0,
			hidden: 1,
		}));
	}

	function counted(asks, values) {
		const lines = {};
		(asks.lines || []).forEach(function (line, index) {
			const pieces = Number(values["line_" + index]) || 0;
			if (pieces > 0) lines[line.key] = pieces;
		});
		return lines;
	}

	// What stops the press, in a sentence, before anything is sent.
	function missing(asks, values) {
		if (NAMES_GOODS.indexOf(values.wants) < 0) return null;
		const over = (asks.lines || []).find((line, index) => (Number(values["line_" + index]) || 0) > Number(line.pieces));
		if (over) return t("The customer has {0} of {1}. Type that many or fewer.", [over.pieces, over.title]);
		return Object.keys(counted(asks, values)).length ? null : t("Say which goods it is about: type how many.");
	}

	// `context`: {frappe, reload}, as the order's line has it.
	function open(asks, context) {
		const frappe = context.frappe;
		if (!asks || !(asks.wants || []).length) return undefined;
		const first = asks.wants.length === 1 ? asks.wants[0].key : "";
		const dialog = new frappe.ui.Dialog({
			title: t("What does the customer want?"),
			fields: [
				{
					fieldtype: "Select",
					fieldname: "wants",
					label: t("The customer wants to"),
					options: (first ? [] : [{ value: "", label: "" }]).concat(asks.wants.map((one) => ({ value: one.key, label: one.label }))),
					default: first,
					reqd: 1,
					onchange: () => follow(),
				},
			]
				.concat(countFields(asks))
				.concat([
					{ fieldtype: "Small Text", fieldname: "words", label: t("In the customer's words"), reqd: 1 },
					{ fieldtype: "HTML", fieldname: "next" },
				]),
			primary_action_label: t("Write it down"),
			primary_action: function (values) {
				const stops = missing(asks, values);
				if (stops) return frappe.msgprint(esc(stops));
				return frappe.call({
					method: METHOD + "about",
					args: { sales_order: asks.sales_order, wants: values.wants, words: values.words, lines: JSON.stringify(counted(asks, values)) },
					freeze: true,
					callback: function (response) {
						const answer = response && response.message;
						if (!answer) return;
						dialog.hide();
						frappe.show_alert({ message: t("Written down"), indicator: "green" });
						if (answer.open) frappe.set_route("Form", answer.open.doctype, answer.open.name);
						else if (context.reload) context.reload();
					},
				});
			},
		});

		// What happens then, and the press named by its outcome, for what was chosen.
		function follow() {
			const choice = choiceOf(asks, dialog.get_value("wants"));
			const names = Boolean(choice) && NAMES_GOODS.indexOf(choice.key) >= 0;
			(asks.lines || []).forEach((line, index) => dialog.set_df_property("line_" + index, "hidden", names ? 0 : 1));
			dialog.fields_dict.next.$wrapper.html(choice ? "<p><strong>" + esc(t("What happens then")) + "</strong><br>" + esc(choice.next) + "</p>" : "");
			dialog.get_primary_btn().text(choice ? choice.press : t("Write it down"));
		}

		dialog.show();
		follow();
		return dialog;
	}

	// Which rows of a return change when some of its goods are broken. `typed` is one answer for each row: a
	// count, or the serial numbers that were ticked. ERPNext counts a return below nothing.
	function split(rows, typed, place) {
		const changed = [];
		const added = [];
		rows.forEach(function (row, index) {
			const ticked = Array.isArray(typed[index]) ? typed[index] : null;
			const factor = Number(row.conversion_factor) || 1;
			const bad = ticked ? ticked.length / factor : Number(typed[index]) || 0;
			const all = Math.abs(Number(row.qty) || 0);
			if (bad <= 0) return;
			if (bad >= all) return changed.push({ row: row, field: "warehouse", value: place });
			if (ticked) {
				const good = numbers().numbersOf(row).filter((one) => !ticked.includes(one));
				changed.push({ row: row, field: "serial_no", value: good.join("\n") });
			}
			changed.push({ row: row, field: "qty", value: -Number((all - bad).toFixed(9)) });
			const apart = { qty: -bad, stock_qty: -bad * factor, warehouse: place };
			SAME.forEach(function (field) {
				if (row[field] !== undefined && row[field] !== null) apart[field] = row[field];
			});
			if (ticked) apart.serial_no = ticked.join("\n");
			return added.push(apart);
		});
		return { changed: changed, added: added };
	}

	function askBroken(frm, frappe, place) {
		const { numbersOf, ticks, titleOf: named } = numbers();
		const rows = (frm.doc.items || []).filter((row) => row.item_code && Number(row.qty) < 0 && row.warehouse !== place);
		if (!rows.length) return frappe.msgprint(esc(t("All of them go to {0} already.", [place])));
		const dialog = new frappe.ui.Dialog({
			title: t("How many are broken?"),
			fields: [
				{ fieldtype: "HTML", fieldname: "intro", options: "<p>" + esc(t("They go to {0}. Nobody can sell them from there.", [place])) + "</p>" },
			].concat(
				rows.map((row, index) =>
					numbersOf(row).length
						? ticks("bad_" + index, esc(named(row)) + ". " + esc(t("Tick the broken ones")), row)
						: {
								fieldtype: "Float",
								fieldname: "bad_" + index,
								label: esc(t("{0} ({1} came back)", [named(row), Math.abs(Number(row.qty))])),
								default: rows.length === 1 && Number(row.qty) === -1 ? 1 : 0,
							}
				)
			),
			primary_action_label: t("Put them apart"),
			primary_action: function (values) {
				const typed = rows.map((row, index) => values["bad_" + index] || 0);
				const over = rows.find((row, index) => !Array.isArray(typed[index]) && Number(typed[index]) > Math.abs(Number(row.qty)));
				if (over) return frappe.msgprint(esc(t("Only {0} of {1} came back. Type that many or fewer.", [Math.abs(Number(over.qty)), named(over)])));
				const found = split(rows, typed, place);
				if (!found.changed.length) return frappe.msgprint(esc(t("Type how many are broken, or close this window.")));
				dialog.hide();
				return putApart(frm, frappe, found);
			},
		});
		dialog.show();
		return dialog;
	}

	function putApart(frm, frappe, found) {
		found.added.forEach((row) => frm.add_child("items", row));
		// The pieces were just ticked: the smaller quantity asks for nothing again (store_guided_numbers.js).
		frm.cetech_which = true;
		return found.changed
			.reduce((before, one) => before.then(() => frappe.model.set_value(one.row.doctype, one.row.name, one.field, one.value)), Promise.resolve())
			.then(function () {
				frm.cetech_which = false;
				frm.dirty();
				frm.refresh_field("items");
				frappe.show_alert({ message: t("The broken ones stand apart"), indicator: "green" });
				// A draft is saved at once, so that its line says where the goods go. A new one waits for its Save.
				return frm.is_new() ? undefined : frm.save();
			});
	}

	return { askBroken: askBroken, counted: counted, missing: missing, open: open, split: split };
});
