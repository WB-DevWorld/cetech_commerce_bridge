// Copyright (c) 2026, CETECH Ghana
// License: MIT. See license.txt

frappe.ui.form.on("AccessLobby Settings", {
	refresh(frm) {
		const method = "cetech_commerce_bridge.commerce_bridge.doctype.accesslobby_settings.accesslobby_settings";
		frappe.call(`${method}.addresses`).then((r) => {
			const rows = (r.message || [])
				.map(
					([label, value]) =>
						`<tr><td>${frappe.utils.escape_html(label)}</td><td><code>${frappe.utils.escape_html(value)}</code></td></tr>`
				)
				.join("");
			frm.fields_dict.addresses.$wrapper.html(
				`<p>${__("Register exactly these. AccessLobby does not let them be changed later.")}</p><table class="table table-bordered">${rows}</table>`
			);
		});
		if (frm.doc.enabled) {
			show_waiting(frm, method);
		}
		frm.add_custom_button(__("Test the connection"), () => {
			if (frm.is_dirty()) {
				frappe.msgprint(__("Save first. The test uses the saved settings."));
				return;
			}
			frappe.call({ method: `${method}.test_connection`, type: "POST", freeze: true }).then((r) => {
				const said = r.message || [];
				frappe.msgprint({
					title: __("AccessLobby"),
					indicator: said.every((row) => row.ok) ? "green" : "red",
					message: said
						.map((row) => `${frappe.utils.escape_html(row.label)}: ${frappe.utils.escape_html(row.text)}`)
						.join("<br>"),
				});
			});
		});
	},
});

// Staff who are not connected yet, each with a button for their joining link.
function show_waiting(frm, method) {
	frappe.call(`${method}.staff_not_connected`).then((r) => {
		const people = r.message || [];
		const $box = $(frm.fields_dict.waiting.wrapper).empty();
		if (!people.length) {
			$box.append($("<p>").text(__("Everybody on the staff is connected or keeps a password.")));
			return;
		}
		$box.append(
			$("<p>").text(
				__(
					"{0} staff logins are not connected. While passwords work, each person connects on /signin/accesslobby. Otherwise give them a joining link.",
					[people.length]
				)
			)
		);
		const $rows = $("<tbody>").appendTo($('<table class="table table-bordered">').appendTo($box));
		people.forEach((person) => {
			const $row = $("<tr>").appendTo($rows);
			$("<td>").text(`${person.full_name || ""} (${person.name})`).appendTo($row);
			$('<button type="button" class="btn btn-default btn-xs">')
				.text(__("Make a joining link"))
				.on("click", () => make_link(method, person))
				.appendTo($('<td class="text-right">').appendTo($row));
		});
	});
}

function make_link(method, person) {
	frappe.call({ method: `${method}.make_joining_link`, type: "POST", args: { user: person.name } }).then((r) => {
		if (!r.message) {
			return;
		}
		const dialog = new frappe.ui.Dialog({
			title: __("Joining Link for {0}", [person.full_name || person.name]),
			fields: [
				{ fieldtype: "Small Text", fieldname: "link", label: __("Link"), read_only: 0, default: r.message.link },
				{ fieldtype: "HTML", fieldname: "help" },
			],
			primary_action_label: __("Copy the link"),
			primary_action: () => frappe.utils.copy_to_clipboard(r.message.link),
		});
		dialog.fields_dict.help.$wrapper.text(
			__(
				"Whoever opens it gets into this login, so give it to {0} alone. It works once, for {1} hours, and is not shown again. They need an AccessLobby account that has been let into this site.",
				[person.full_name || person.name, r.message.hours]
			)
		);
		dialog.show();
	});
}
