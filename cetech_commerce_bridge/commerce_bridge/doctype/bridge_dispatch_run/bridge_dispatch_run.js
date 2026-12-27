// Copyright (c) 2026, CETECH Ghana
// License: MIT. See license.txt

// A run is looked after on its own page (public/js/store_guided_runs.js): its link, how each delivery went,
// the cash. This record keeps what was said there.
frappe.ui.form.on("Bridge Dispatch Run", {
	refresh(frm) {
		if (frm.is_new()) return;
		frm.add_custom_button(__("Open the rider's run"), () =>
			frappe.set_route("store-home", "run", frm.doc.delivery_trip)
		).addClass("btn-primary");
	},
});
