# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

"""Give each profile made before 0.1.2 its on-screen name.

A display field: this patch does not change ``modified`` and touches nothing a plan is
built from, so a captured plan stays as current as it was.
"""


def execute():
	import frappe

	from cetech_commerce_bridge.woocommerce.profile import profile_title

	doctype = "PIM WooCommerce Publication Profile"
	if not frappe.db.has_column(doctype, "profile_title"):
		return
	for row in frappe.get_all(
		doctype,
		filters={"profile_title": ["in", ["", None]]},
		fields=["name", "product_model", "sales_surface", "locale"],
	):
		frappe.db.set_value(
			doctype,
			row.name,
			"profile_title",
			profile_title(row.product_model, row.sales_surface, row.locale),
			update_modified=False,
		)
