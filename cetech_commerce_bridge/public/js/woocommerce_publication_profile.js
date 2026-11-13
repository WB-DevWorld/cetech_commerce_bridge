frappe.ui.form.on("PIM WooCommerce Publication Profile", {
	refresh(frm) {
		const allowed =
			frappe.session.user === "Administrator" ||
			frappe.user.has_role("PIM Manager") ||
			frappe.user.has_role("System Manager");
		if (!allowed || frm.is_new()) {
			return;
		}
		frm.add_custom_button(
			__("Capture plan for review"),
			() => {
				frappe.call({
					method: "cetech_commerce_bridge.woocommerce.plan_snapshots.capture_woocommerce_plan",
					args: { profile_name: frm.doc.name },
					freeze: true,
					callback(response) {
						if (response.message) {
							frappe.set_route("Form", "PIM WooCommerce Plan Snapshot", response.message);
						}
					},
				});
			},
			__("Publication")
		);
	},
});
