// Copyright (c) 2026, CETECH Ghana
// License: MIT. See license.txt

// A run's rider link: make a new one (the old one stops) or stop it now, such as when a phone is lost.
frappe.ui.form.on("Bridge Dispatch Run", {
	refresh(frm) {
		if (frm.is_new()) return;
		const call = (method, then) =>
			frappe.call({
				method: "cetech_commerce_bridge.dispatch.board." + method,
				args: { delivery_trip: frm.doc.delivery_trip },
				freeze: true,
				callback: (r) => {
					frm.reload_doc();
					then(r.message || {});
				},
			});
		frm.add_custom_button(__("New Link"), () =>
			call("new_link", (made) => {
				const box = $("<div>");
				$("<p>").text(__("Send this link to the rider. It is shown only now.")).appendTo(box);
				$("<code>").text(made.link || "").appendTo(box);
				frappe.msgprint({ title: __("Rider's link"), message: box });
			})
		);
		frm.add_custom_button(__("Stop Link"), () =>
			frappe.confirm(__("The rider's link stops working now. Go on?"), () =>
				call("stop_link", () => frappe.show_alert(__("The link no longer works.")))
			)
		);
		frm.add_custom_button(__("Cash Handed In"), () =>
			frappe.call({
				method: "cetech_commerce_bridge.dispatch.cash.hand_in",
				args: { delivery_trip: frm.doc.delivery_trip },
				freeze: true,
				callback: (r) => {
					frm.reload_doc();
					if (r.message && r.message.journal_entry) {
						frappe.set_route("Form", "Journal Entry", r.message.journal_entry);
					}
				},
			})
		);
	},
});
