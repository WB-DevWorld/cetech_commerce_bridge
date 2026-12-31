// Copyright (c) 2026, CETECH Ghana
// License: MIT. See license.txt

// New products and choices at the shops, until they are on sale. Tick lines, then Actions: Leave to a person.
frappe.listview_settings["Bridge New Arrival"] = {
	add_fields: ["state"],
	get_indicator(doc) {
		const colour = { "Not Complete Yet": "orange", "Going on Sale": "blue", "On Sale": "green" };
		return [__(doc.state), colour[doc.state] || "gray", "state,=," + doc.state];
	},
	onload(listview) {
		listview.page.add_actions_menu_item(__("Leave to a person"), () => {
			const names = listview.get_checked_items(true);
			if (!names.length) {
				frappe.msgprint(__("Tick the products first."));
				return;
			}
			frappe.call({
				method: "cetech_commerce_bridge.woocommerce.arrivals.leave_to_a_person",
				args: { names: names },
				freeze: true,
				callback: () => listview.refresh(),
			});
		});
	},
};
