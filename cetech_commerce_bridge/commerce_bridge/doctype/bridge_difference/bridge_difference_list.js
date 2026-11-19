// Copyright (c) 2026, CETECH Ghana
// License: MIT. See license.txt

// The differences the regular comparison found. Tick lines, then Actions: Mark seen or Mark
// resolved, with a note. Assign To (Actions) gives a difference an owner.
frappe.listview_settings["Bridge Difference"] = {
	add_fields: ["state"],
	get_indicator(doc) {
		const colour = { Open: "red", Seen: "orange", Resolved: "green", "No Longer True": "gray" };
		return [__(doc.state), colour[doc.state] || "gray", "state,=," + doc.state];
	},
	onload(listview) {
		const mark = (state) => {
			const names = listview.get_checked_items(true);
			if (!names.length) {
				frappe.msgprint(__("Tick the differences first."));
				return;
			}
			frappe.prompt(
				[
					{
						fieldname: "note",
						fieldtype: "Small Text",
						label: __("Note"),
						reqd: state === "Resolved" ? 1 : 0,
						description: __("What you found or did, for whoever reads it later."),
					},
				],
				(values) =>
					frappe.call({
						method: "cetech_commerce_bridge.woocommerce.comparison.mark",
						args: { names: names, state: state, note: values.note },
						freeze: true,
						callback() {
							listview.refresh();
						},
					}),
				state === "Seen" ? __("Mark seen") : __("Mark resolved"),
				state === "Seen" ? __("Mark seen") : __("Mark resolved")
			);
		};
		listview.page.add_actions_menu_item(__("Mark seen"), () => mark("Seen"));
		listview.page.add_actions_menu_item(__("Mark resolved"), () => mark("Resolved"));
	},
};
