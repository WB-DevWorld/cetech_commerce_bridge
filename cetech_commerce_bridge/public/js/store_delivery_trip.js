// ERPNext's Delivery Trip of a rider's run (dispatch/board.py): the way to the run's page, where the rider's
// link is made and each delivery is written down. A trip that somebody made here by hand has no such page.
;frappe.ui.form.on("Delivery Trip", {
	refresh(frm) {
		if (frm.is_new() || !frappe.model.can_read("Bridge Dispatch Run")) return;
		frappe.db.exists("Bridge Dispatch Run", frm.doc.name).then((found) => {
			if (!found || frm.is_new()) return;
			frm.add_custom_button(__("Open the rider's run"), () => frappe.set_route("store-home", "run", frm.doc.name));
		});
	},
});
