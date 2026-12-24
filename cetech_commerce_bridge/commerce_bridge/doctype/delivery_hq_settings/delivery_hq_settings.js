// Copyright (c) 2026, CETECH Ghana
// License: MIT. See license.txt

frappe.ui.form.on("Delivery HQ Settings", {
	refresh(frm) {
		const kinds = [
			["origins", __("Warehouses")],
			["pickup_points", __("Pickup points")],
			["holidays", __("Holidays")],
			["products", __("Products (first 20)")],
		];
		for (const [kind, label] of kinds) {
			frm.add_custom_button(
				label,
				() =>
					frappe.call({
						method: "cetech_commerce_bridge.delivery_hq.preview.preview_masters",
						args: { kind },
						freeze: true,
						callback: (r) => {
							const answer = r.message || {};
							const dialog = new frappe.ui.Dialog({
								title: __("What would be sent: {0}", [label]),
								size: "large",
								fields: [{ fieldtype: "HTML", fieldname: "body" }],
							});
							const note = answer.preview_note
								? `<p>${frappe.utils.escape_html(answer.preview_note)}</p>`
								: "";
							const text = frappe.utils.escape_html(JSON.stringify(answer.items || [], null, 2));
							dialog.fields_dict.body.$wrapper.html(
								`${note}<p>${__("{0} entries. Nothing was sent.", [(answer.items || []).length])}</p><pre style="max-height:60vh;overflow:auto">${text}</pre>`
							);
							dialog.show();
						},
					}),
				__("Preview")
			);
		}
	},
});
