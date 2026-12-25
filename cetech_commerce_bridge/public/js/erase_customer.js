// Copyright (c) 2026, CETECH Ghana
// License: MIT. See license.txt

// Erase this customer's details: in a System Manager's menu on a Store Order, a Store Customer and a
// Trade Account Request (erasing.py, docs/PERSONAL_DATA.md). It first shows what the store app holds
// and what stays; the word is typed on the same page, and only then is anything erased. `page` makes
// what is shown from the server's answer and touches no screen.
(function (root, factory) {
	const api = factory();
	if (typeof module === "object" && module.exports) {
		module.exports = api;
	}
	if (root.frappe && root.frappe.ui && root.frappe.ui.form) {
		for (const doctype of api.STARTS) {
			root.frappe.ui.form.on(doctype, {
				refresh(frm) {
					api.mount(frm);
				},
			});
		}
	}
})(typeof globalThis !== "undefined" ? globalThis : this, function () {
	"use strict";

	const STARTS = ["Bridge Store Order", "Bridge Store Customer", "Bridge Trade Request"];
	const LOOK = "cetech_commerce_bridge.erasing.look";
	const ERASE = "cetech_commerce_bridge.erasing.erase";
	const BUTTON = "Erase this customer's details";

	function translate(text) {
		return typeof __ === "function" ? __(text) : text;
	}

	function escape(value) {
		return String(value === null || value === undefined ? "" : value)
			.replace(/&/g, "&amp;")
			.replace(/</g, "&lt;")
			.replace(/>/g, "&gt;")
			.replace(/"/g, "&quot;")
			.replace(/'/g, "&#39;");
	}

	// The address of a record's own page: "Sales Order" at /desk/sales-order.
	function link(doctype, name, words) {
		const route = doctype.toLowerCase().replace(/ /g, "-");
		return `<a href="/desk/${route}/${encodeURIComponent(name)}" target="_blank" rel="noopener">${escape(words || name)}</a>`;
	}

	function orders(rows) {
		return rows
			.map((row) => {
				const about = [row.store, row.placed, row.who].filter(Boolean).map(escape).join(", ");
				return `<li>${link("Bridge Store Order", row.name, row.number || row.name)} (${about})</li>`;
			})
			.join("");
	}

	function part(title, inside) {
		return `<h5>${escape(translate(title))}</h5>${inside}`;
	}

	function left(rows) {
		const lines = (rows || []).map((row) => {
			const more = row.total - row.names.length;
			const names = row.names.map((name) => link(row.doctype, name)).join(", ");
			const rest = more > 0 ? " " + escape(translate("and {0} more").replace("{0}", more)) : "";
			return `<li>${escape(row.label)}: ${names}${rest}</li>`;
		});
		return lines.length ? `<ul>${lines.join("")}</ul>` : `<p>${escape(translate("Nothing found there."))}</p>`;
	}

	function page(answer) {
		const parts = [];
		for (const reason of answer.blocked || []) {
			parts.push(`<p class="text-danger">${escape(reason)}</p>`);
		}
		if (answer.several_names) {
			const text = translate(
				"These orders carry {0} different names. Check that they are all this customer's before you go on."
			).replace("{0}", answer.several_names);
			parts.push(`<p class="text-danger">${escape(text)}</p>`);
		}
		parts.push(part("What the store app holds", `<p>${escape(answer.words)}</p><ul>${orders(answer.orders || [])}</ul>`));
		parts.push(
			part(
				"What is erased",
				`<p>${escape(
					translate(
						"The name, email, phone, address and note, and the business details of a trade account request. In notes that staff wrote, the name, email and phone are taken out: read those notes yourself for anything else."
					)
				)}</p>`
			)
		);
		parts.push(
			part(
				"What stays",
				`<p>${escape(
					translate(
						"The order numbers, dates, amounts, goods, payment references and the customer's number at the shop, because the books need them."
					)
				)}</p>`
			)
		);
		if ((answer.maybe || []).length) {
			parts.push(part("May be the same customer", `<p>${escape(answer.maybe_words)}</p><ul>${orders(answer.maybe)}</ul>`));
		}
		parts.push(
			part(
				"What you do by hand",
				`<p>${escape(
					translate(
						"The store app does not change these records in ERPNext. Tax law asks for some of them to be kept. The shop itself, and old backups, hold the details too."
					)
				)}</p>${left(answer.erpnext)}`
			)
		);
		return parts.join("");
	}

	function show(frm, answer) {
		const blocked = (answer.blocked || []).length > 0;
		const dialog = new frappe.ui.Dialog({
			title: translate(BUTTON),
			size: "large",
			fields: [
				{ fieldname: "page", fieldtype: "HTML", options: page(answer) },
				{
					fieldname: "typed",
					fieldtype: "Data",
					label: translate("Type {0} to confirm").replace("{0}", answer.word),
					description: translate("This cannot be undone."),
					hidden: blocked ? 1 : 0,
				},
			],
			primary_action_label: blocked ? translate("Close") : translate("Erase the details"),
			primary_action(values) {
				if (blocked) {
					dialog.hide();
					return;
				}
				frappe
					.call({
						method: ERASE,
						type: "POST",
						args: { doctype: frm.doctype, name: frm.docname, seen: answer.seen, typed: values.typed || "" },
						freeze: true,
					})
					.then(({ message }) => {
						if (!message) {
							return;
						}
						dialog.hide();
						frm.reload_doc();
						frappe.msgprint({
							title: translate("The details are erased"),
							message:
								`<p>${escape(message.words)}. ${link("Bridge Erasure", message.log, translate("What was kept about it"))}</p>` +
								part("What you do by hand now", left(message.erpnext)),
						});
					});
			},
		});
		dialog.show();
	}

	function mount(frm) {
		if (frm.is_new() || !frappe.user.has_role("System Manager")) {
			return;
		}
		// In the menu, not beside the day's buttons: it is seldom needed and cannot be undone.
		frm.page.add_menu_item(translate(BUTTON), () =>
			frappe
				.call({ method: LOOK, args: { doctype: frm.doctype, name: frm.docname }, freeze: true })
				.then(({ message }) => message && show(frm, message))
		);
	}

	return { STARTS, page, left, mount };
});
