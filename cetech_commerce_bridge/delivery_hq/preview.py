# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

"""Preview, for a System Manager, of what would be sent to Delivery HQ. It sends nothing."""

import frappe
from frappe import _

from cetech_commerce_bridge.delivery_hq import masters

PREVIEW_PRODUCTS = 20


@frappe.whitelist()
def preview_masters(kind):
	"""The set of ``kind`` as it would be sent, with products cut to the first 20."""
	frappe.only_for("System Manager")
	if kind not in masters.KINDS:
		frappe.throw(_("Unknown kind of master data: {0}").format(kind))
	if kind == "products":
		answer = masters.build("products", limit=PREVIEW_PRODUCTS)
		total = frappe.db.count("Item", {"disabled": 0, "is_stock_item": 1, "has_variants": 0})
		answer["preview_note"] = _("First {0} of {1} products.").format(min(total, PREVIEW_PRODUCTS), total)
		return answer
	return masters.build(kind)
