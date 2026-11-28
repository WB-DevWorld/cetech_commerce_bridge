// Copyright (c) 2026, CETECH Ghana
// License: MIT. See license.txt

// The holding list of a store's products: each line in the colour of how it matched, and the
// bulk steps of the intake. Choose lines, then Actions: confirm their suggested PIM products,
// or leave them for later. At most 200 at a time; each step is an intake batch that can be undone.
frappe.listview_settings["Bridge Store Product"] = {
	add_fields: ["match_status", "gone_from_store", "suggestion", "intake_state"],
	get_indicator(doc) {
		if (doc.gone_from_store) {
			return [__("Gone From the Store"), "gray", "gone_from_store,=,1"];
		}
		if (doc.intake_state === "Matched by a Person") {
			return [__("Matched by a Person"), "green", "intake_state,=,Matched by a Person"];
		}
		if (doc.intake_state === "Taken In as New") {
			return [__("Taken In as New"), "green", "intake_state,=,Taken In as New"];
		}
		if (doc.intake_state === "Taken In as Imported") {
			return [__("Taken In as Imported"), "green", "intake_state,=,Taken In as Imported"];
		}
		if (doc.intake_state === "Left for Later") {
			return [__("Left for Later"), "gray", "intake_state,=,Left for Later"];
		}
		const colour = { "Same Product": "green", "Possibly the Same": "orange", "New to the PIM": "blue" };
		if (doc.suggestion) {
			return [__(doc.suggestion), colour[doc.suggestion] || "gray", "suggestion,=," + doc.suggestion];
		}
		return [__(doc.match_status), "gray", "match_status,=," + doc.match_status];
	},
	onload(listview) {
		const run = (method, label, done) => {
			const names = listview.get_checked_items(true);
			if (!names.length) {
				frappe.msgprint(__("Tick the store products first."));
				return;
			}
			frappe.confirm(__("{0} for the {1} store products ticked? It is one intake batch, and it can be undone.", [label, names.length]), () =>
				frappe.call({
					method: method,
					args: { names: names },
					freeze: true,
					callback(r) {
						frappe.show_alert({ message: __(done, [names.length, r.message]), indicator: "green" });
						listview.refresh();
					},
				})
			);
		};
		listview.page.add_actions_menu_item(__("Confirm suggested matches"), () =>
			run("cetech_commerce_bridge.woocommerce.intake.confirm_matches", __("Confirm the suggested PIM product"), "{0} matched in batch {1}.")
		);
		listview.page.add_actions_menu_item(__("Take in as new"), () =>
			run(
				"cetech_commerce_bridge.woocommerce.take_in.take_in_as_new",
				__("Make a new PIM product, with its items and their ERPNext Items,"),
				"{0} taken in as new in batch {1}."
			)
		);
		listview.page.add_actions_menu_item(__("Leave for later"), () =>
			run("cetech_commerce_bridge.woocommerce.intake.leave_for_later", __("Leave for later"), "{0} left for later in batch {1}.")
		);
	},
};
