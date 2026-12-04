// Copyright (c) 2026, CETECH Ghana
// License: MIT. See license.txt

// What Take in as imported could not read into the PIM, one line each, with the reason. Tick the
// lines that have been dealt with and choose Actions > Dealt with; the note says what was done.
frappe.listview_settings["Bridge Intake Exception"] = {
	add_fields: ["state", "held_back"],
	get_indicator(doc) {
		if (doc.state === "Dealt With") {
			return [__("Dealt With"), "green", "state,=,Dealt With"];
		}
		if (cint(doc.held_back)) {
			return [__("Held Back"), "orange", "held_back,=,1|state,=,Open"];
		}
		return [__("Open"), "blue", "state,=,Open"];
	},
	onload(listview) {
		const may =
			frappe.session.user === "Administrator" || frappe.user.has_role("PIM Manager") || frappe.user.has_role("System Manager");
		if (!may) {
			return;
		}
		listview.page.add_actions_menu_item(__("Dealt with"), () => {
			const names = listview.get_checked_items(true);
			if (!names.length) {
				frappe.msgprint(__("Tick the exceptions first."));
				return;
			}
			frappe.prompt(
				{ fieldname: "note", fieldtype: "Small Text", label: __("What was done"), reqd: 1 },
				(values) =>
					frappe.call({
						method: "cetech_commerce_bridge.woocommerce.take_in_imported.mark_dealt_with",
						args: { names: names, note: values.note },
						freeze: true,
						callback(r) {
							frappe.show_alert({ message: __("{0} marked as dealt with.", [r.message]), indicator: "green" });
							listview.refresh();
						},
					}),
				__("Dealt with"),
				__("Mark as dealt with")
			);
		});
	},
};
