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
		total = len(
			frappe.get_all(
				masters.LISTING,
				filters={"enabled": 1, "approval_current": 1, "item_code": ["is", "set"]},
				pluck="item_code",
				distinct=True,
			)
		)
		answer["preview_note"] = _("First {0} products and packs, of {1} stock items.").format(
			len(answer["items"]), total
		)
		return answer
	return masters.build(kind)
