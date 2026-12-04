// Copyright (c) 2026, CETECH Ghana
// License: MIT. See license.txt

// The map: tick suggested lines and confirm them together. Open a line to correct it. A category
// line with a PIM category but no PIM family reads "Mapped, No Family": its products are not
// taken in until a PIM Manager chooses a family on it.
frappe.listview_settings["Bridge Map Line"] = {
	add_fields: ["state", "kind", "pim_family"],
	get_indicator(doc) {
		if (doc.state === "Mapped" && doc.kind === "Category" && !doc.pim_family) {
			return [__("Mapped, No Family"), "orange", "state,=,Mapped|kind,=,Category|pim_family,is,not set"];
		}
		const colour = { "To Map": "red", Suggested: "orange", Mapped: "green", "Leave Out": "gray" };
		return [__(doc.state), colour[doc.state] || "gray", "state,=," + doc.state];
	},
	onload(listview) {
		listview.page.add_actions_menu_item(__("Confirm suggestions"), () => {
			const names = listview.get_checked_items(true);
			if (!names.length) {
				frappe.msgprint(__("Tick the map lines first."));
				return;
			}
			frappe.call({
				method: "cetech_commerce_bridge.woocommerce.intake.confirm_map_lines",
				args: { names: names },
				freeze: true,
				callback(r) {
					frappe.show_alert({ message: __("{0} confirmed. Lines that were not Suggested were left as they are.", [r.message]), indicator: "green" });
					listview.refresh();
				},
			});
		});
	},
};
