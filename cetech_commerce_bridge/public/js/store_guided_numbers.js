// Copyright (c) 2026, CETECH Ghana
// License: MIT. See license.txt

// The window for serial numbers, batches and expiry dates on a Purchase Receipt, and for the serial numbers
// of a parcel on an order's Delivery Note (guided/numbers.py, which decides everything: what is asked for,
// what cannot be right, and how ERPNext keeps it).
//
// One window for the whole delivery. A batch that is the only one of its goods takes all of their pieces, so
// nobody types a count twice; the boxes for pieces come with the second batch. A scanner types each serial
// number on a line of its own. What is refused is said over the window, and what was typed stays.
//
// And where fewer pieces go than serial numbers stand on a row, on the way to the shelf, back to the
// supplier, or back from a customer: a window to tick which ones (`askWhich`).
;(function (root, factory) {
	const node = typeof module === "object" && module.exports;
	const api = factory(node ? require("./store_guided_requests.js") : root.storeGuidedRequests);
	if (node) module.exports = api;
	if (root.storeGuidedNumbers) return;
	root.storeGuidedNumbers = api;
	// Once, however many of the forms are opened, and here: the files that start the lines over the forms may
	// have run already for a form that moves no goods (a Purchase Order, a Sales Order), without this one.
	if (!node) api.wire(root);
})(typeof globalThis !== "undefined" ? globalThis : this, function (shared) {
	"use strict";

	const { esc, muted, t } = shared || {};
	const METHOD = "cetech_commerce_bridge.guided.numbers.";
	const STYLE =
		"<style>.cb-numbers{padding:12px 0;border-top:1px solid var(--border-color)}.cb-numbers:first-of-type{border-top:0;padding-top:0}" +
		".cb-numbers label{display:block;font-weight:400;margin:0}.cb-numbers .cb-batch{display:flex;flex-wrap:wrap;gap:8px 12px;align-items:flex-end;margin:8px 0}" +
		".cb-numbers .cb-batch>label{flex:1 1 150px}.cb-numbers .cb-batch>.cb-few{flex:0 1 110px}.cb-numbers .cb-tick{display:flex;gap:6px;align-items:center;margin-top:6px}" +
		".cb-numbers textarea{min-height:88px}</style>";

	// "3 good pieces", "3 good pieces and 1 damaged".
	function counted(line) {
		if (line.out) return t(line.good === 1 ? "{0} piece goes out" : "{0} pieces go out", [line.good]);
		const good = t(line.good === 1 ? "{0} good piece was counted" : "{0} good pieces were counted", [line.good]);
		return line.bad ? good + ", " + t("and {0} damaged or wrong", [line.bad]) : good;
	}

	const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];

	// "2027-04-03" as "3 Apr 2027": a browser shows a date in the order of its own country, and 03/04 is
	// two days.
	function inWords(date) {
		const [year, month, day] = String(date || "").split("-").map(Number);
		return year > 1999 && MONTHS[month - 1] && day ? day + " " + t(MONTHS[month - 1]) + " " + year : "";
	}

	function batchHtml(line, batch, several) {
		const box = (name, label, value) =>
			'<label class="cb-few">' + esc(label) + '<input class="form-control" data-is="' + name + '" type="number" min="0" step="any" value="' + esc(value) + '"></label>';
		return (
			'<div class="cb-batch">' +
			"<label>" +
			esc(t("Batch number on the pack")) +
			'<input class="form-control" data-is="batch" type="text" autocomplete="off" value="' +
			esc(batch.batch) +
			'"></label>' +
			"<label>" +
			esc(line.expiry ? t("Expiry date") : t("Expiry date, if the pack has one")) +
			' <strong data-says="expiry">' +
			esc(inWords(batch.expiry)) +
			'</strong><input class="form-control" data-is="expiry" type="date" value="' +
			esc(batch.expiry) +
			'"></label>' +
			(several
				? box("good", t("Good pieces"), batch.good || "") +
					(line.bad ? box("bad", t("Damaged"), batch.bad || "") : "") +
					'<button type="button" class="btn btn-default btn-sm" data-does="less">' +
					esc(t("Take this batch out")) +
					"</button>"
				: "") +
			'<label class="cb-tick" style="flex:1 1 100%"><input type="checkbox" data-is="unnumbered"' +
			(batch.unnumbered ? " checked" : "") +
			"> " +
			esc(t("No number on the pack: one is made, and you write it on the goods")) +
			"</label></div>"
		);
	}

	function serialsHtml(name, label, numbers) {
		return (
			"<label>" +
			esc(label) +
			'<textarea class="form-control" data-is="' +
			name +
			'" spellcheck="false" autocapitalize="characters">' +
			// Frappe takes the line breaks out of a window's HTML: they are written as characters.
			(numbers || []).map(esc).join("&#10;") +
			'</textarea></label><p class="cb-muted" data-count="' +
			name +
			'"></p>'
		);
	}

	function lineHtml(line) {
		const known = line.batches.length ? line.batches : line.known || [];
		const batches = known.length ? known : [{ batch: "", expiry: "", good: line.good, bad: line.bad }];
		let html = '<section class="cb-numbers" data-row="' + esc(line.row) + '"><strong>' + esc(line.title) + "</strong> " + muted(counted(line));
		if (line.batch) {
			html += '<div data-batches="1">' + batches.map((batch) => batchHtml(line, batch, batches.length > 1)).join("") + "</div>";
			if (!line.serial) html += '<button type="button" class="btn btn-default btn-sm" data-does="more">' + esc(t("Some are of another batch")) + "</button>";
		}
		if (line.serial) {
			if (line.good) html += serialsHtml("serials", line.out ? t("Serial number of each piece you packed, one on each line. A scanner can type them.") : t("Serial number of each good piece, one on each line. A scanner can type them."), line.serials);
			if (line.bad) html += serialsHtml("bad_serials", t("Serial number of each damaged piece, one on each line"), line.bad_serials);
			if (!line.out) html += '<button type="button" class="btn btn-default btn-sm" data-does="ours">' + esc(t("No numbers on the pieces: make some")) + "</button>";
		}
		return html + "</section>";
	}

	function windowHtml(lines) {
		const dated = lines.some((line) => line.expiry);
		return (
			STYLE +
			"<p>" +
			esc(
				lines[0].out
					? t("Copy them from the pieces in the parcel, not from a list.")
					: t("Copy them from the goods in front of you. Goods you leave empty can be written down later: nothing goes into stock before.")
			) +
			(dated ? " " + esc(t("Only a month and a year on the pack? Take the last day of that month.")) : "") +
			"</p>" +
			lines.map(lineHtml).join("")
		);
	}

	const numbersIn = (text) => String(text || "").split(/[\n,]/).map((one) => one.trim()).filter(Boolean);

	// Numbers of our own for pieces that carry none: the receipt, the row and a count, so each stays the only one.
	function ourNumbers(receipt, line, many, from) {
		return Array.from({ length: Math.round(many) }, (_, index) => [receipt, line.idx, from + index + 1].join("-"));
	}

	// What the window holds, as numbers.write takes it. One batch alone takes all the pieces.
	function read(box, lines) {
		return lines.map(function (line) {
			const part = [...box.querySelectorAll("[data-row]")].find((one) => one.dataset.row === line.row);
			const value = (at, name) => {
				const input = at.querySelector('[data-is="' + name + '"]');
				return input ? (input.type === "checkbox" ? (input.checked ? 1 : 0) : input.value) : "";
			};
			const batches = [...part.querySelectorAll(".cb-batch")].map((one) => ({
				batch: value(one, "batch"),
				unnumbered: value(one, "unnumbered"),
				expiry: value(one, "expiry"),
				good: value(one, "good"),
				bad: value(one, "bad"),
			}));
			if (batches.length === 1) Object.assign(batches[0], { good: line.good, bad: line.bad });
			return { row: line.row, serials: numbersIn(value(part, "serials")), bad_serials: numbersIn(value(part, "bad_serials")), batches: batches };
		});
	}

	// "2 of 3 written" under each box for serial numbers, and each expiry date in words.
	function count(box, lines) {
		box.querySelectorAll('[data-is="expiry"]').forEach(function (input) {
			input.closest("label").querySelector("[data-says]").textContent = inWords(input.value);
		});
		lines.forEach(function (line) {
			const part = [...box.querySelectorAll("[data-row]")].find((one) => one.dataset.row === line.row);
			[["serials", line.good], ["bad_serials", line.bad]].forEach(function ([name, wanted]) {
				const input = part.querySelector('[data-is="' + name + '"]');
				if (input) part.querySelector('[data-count="' + name + '"]').textContent = t("{0} of {1} written", [numbersIn(input.value).length, wanted]);
			});
		});
	}

	// The batches of one row drawn again, with what is typed in them: a second one brings the boxes for pieces.
	function draw(part, line, batches) {
		part.querySelector("[data-batches]").innerHTML = batches.map((batch) => batchHtml(line, batch, batches.length > 1)).join("");
	}

	function press(box, lines, receipt, button) {
		const part = button.closest("[data-row]");
		const line = lines.find((one) => one.row === part.dataset.row);
		const typed = read(box, lines).find((one) => one.row === line.row);
		if (button.dataset.does === "more") {
			// The pieces are counted for each batch now, so the first one's count is asked for as well.
			if (typed.batches.length === 1) Object.assign(typed.batches[0], { good: "", bad: "" });
			draw(part, line, typed.batches.concat({ batch: "", expiry: "", good: "", bad: "" }));
		} else if (button.dataset.does === "less") {
			const at = [...part.querySelectorAll(".cb-batch")].indexOf(button.closest(".cb-batch"));
			draw(part, line, typed.batches.filter((_, index) => index !== at));
		} else {
			const put = (name, numbers) => {
				const input = part.querySelector('[data-is="' + name + '"]');
				if (input) input.value = numbers.join("\n");
			};
			put("serials", ourNumbers(receipt, line, line.good, 0));
			put("bad_serials", ourNumbers(receipt, line, line.bad, line.good));
			count(box, lines);
		}
	}

	function open(frm, scope) {
		const frappe = scope.frappe;
		if (frm.is_dirty()) return frm.save().then(() => open(frm, scope));
		const receipt = frm.doc.name;
		const record = { name: receipt, doctype: frm.doctype };
		return frappe.call({ method: METHOD + "window", args: record, freeze: true }).then(function (r) {
			const lines = r.message || [];
			if (!lines.length) return undefined;
			const dialog = new frappe.ui.Dialog({
				title: lines[0].out ? t("Which pieces are in the parcel") : t("What stands on the goods"),
				size: "large",
				fields: [{ fieldtype: "HTML", fieldname: "goods", options: windowHtml(lines) }],
				primary_action_label: t("Write them down"),
				primary_action: function () {
					return frappe.call({
						method: METHOD + "write",
						args: Object.assign({ rows: JSON.stringify(read(box, lines)) }, record),
						freeze: true,
						callback: function (answer) {
							dialog.hide();
							if (answer.message) frappe.show_alert({ message: esc(answer.message.said), indicator: "green" }, 10);
							frm.reload_doc();
						},
					});
				},
			});
			const box = dialog.fields_dict.goods.$wrapper[0];
			box.addEventListener("click", function (event) {
				const button = event.target.closest("[data-does]");
				if (button) press(box, lines, receipt, button);
			});
			box.addEventListener("input", () => count(box, lines));
			// A scanner ends each number with Enter: on to the next box, and never the window's own button.
			box.addEventListener("keydown", function (event) {
				if (event.key !== "Enter" || event.target.tagName !== "INPUT") return;
				event.preventDefault();
				event.stopPropagation();
				const boxes = [...box.querySelectorAll("input,textarea")];
				const next = boxes[boxes.indexOf(event.target) + 1];
				if (next) next.focus();
			});
			dialog.show();
			count(box, lines);
			return dialog;
		});
	}

	// ---- Fewer pieces go than serial numbers stand on a row -----------------------------------------

	const numbersOf = (row) => numbersIn(row && row.serial_no);
	const titleOf = (row) => (row.batch_no ? t("{0}, batch {1}", [row.item_name || row.item_code, row.batch_no]) : row.item_name || row.item_code);
	const unsaid = (row) => numbersOf(row).length > 0 && numbersOf(row).length !== Math.abs(Number(row.qty) || 0) * (Number(row.conversion_factor) || 1);

	// The pieces of a row by their serial numbers, each with a box to tick.
	function ticks(name, label, row) {
		return { fieldtype: "MultiCheck", fieldname: name, label: label, columns: 2, options: numbersOf(row).map((one) => ({ label: esc(one), value: one, checked: 0 })) };
	}

	function asks(frm) {
		if (frm.doctype === "Delivery Note" && frm.doc.is_return) return [t("Which pieces came back?"), t("Tick the ones that came back"), t("These came back")];
		if (frm.doctype === "Purchase Receipt") return [t("Which pieces go back to the supplier?"), t("Tick the ones that go"), t("These go back")];
		if (frm.doctype === "Delivery Note") return [t("Which pieces are in the parcel?"), t("Tick the ones you packed"), t("These are in it")];
		// Where they go: the shelf after the check, or another shop or store of the company.
		const to = [...new Set((frm.doc.items || []).map((row) => row.t_warehouse).filter(Boolean))];
		return [to.length === 1 ? t("Which pieces go to {0}?", [to[0]]) : t("Which pieces go to the shelf?"), t("Tick the ones that go"), t("These go")];
	}

	// Which ones: the quantity follows the ticks, and ERPNext gets as many numbers as pieces.
	function askWhich(frm, scope, only) {
		const frappe = scope.frappe;
		const rows = only || (frm.doc.items || []).filter(unsaid);
		if (!rows.length || frm.cetech_which) return undefined;
		const [title, label, done] = asks(frm);
		const dialog = new frappe.ui.Dialog({
			title: title,
			fields: rows.map((row, index) => ticks("go_" + index, esc(titleOf(row)) + ". " + esc(label), row)),
			primary_action_label: done,
			primary_action: function (values) {
				const none = rows.find((_, index) => !(values["go_" + index] || []).length);
				if (none) return frappe.msgprint(esc(t("Tick at least one piece of {0}, or take its row off this form.", [titleOf(none)])));
				dialog.hide();
				frm.cetech_which = true;
				return rows
					.reduce(function (before, row, index) {
						const go = values["go_" + index];
						const back = Number(row.qty) < 0 ? -1 : 1;
						return before
							.then(() => frappe.model.set_value(row.doctype, row.name, "serial_no", go.join("\n")))
							.then(() => frappe.model.set_value(row.doctype, row.name, "qty", (back * go.length) / (Number(row.conversion_factor) || 1)));
					}, Promise.resolve())
					.then(function () {
						frm.cetech_which = false;
						return frm.is_new() ? frm.refresh() : frm.save();
					});
			},
		});
		frm.cetech_which = true;
		dialog.onhide = () => (frm.cetech_which = false);
		dialog.show();
		return dialog;
	}

	// A smaller quantity typed on a row with serial numbers, on a form that our line stands over. Goods that
	// are being counted in are asked about by the line itself, once the count is saved.
	function fewer(frm, cdt, cdn, scope) {
		const row = scope.frappe.get_doc(cdt, cdn);
		if (!frm.cetech_leads || !row || !Number(row.qty) || !unsaid(row)) return undefined;
		if (frm.doctype === "Purchase Receipt" && !frm.doc.is_return) return undefined;
		return askWhich(frm, scope, [row]);
	}

	function wire(scope) {
		["Stock Entry Detail", "Delivery Note Item", "Purchase Receipt Item"].forEach(function (rows) {
			scope.frappe.ui.form.on(rows, { qty: (frm, cdt, cdn) => fewer(frm, cdt, cdn, scope) });
		});
	}

	return { askWhich, counted, fewer, numbersOf, ticks, titleOf, unsaid, wire, inWords, lineHtml, open, ourNumbers, press, read, windowHtml };
});
