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
