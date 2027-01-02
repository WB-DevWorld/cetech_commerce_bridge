# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

"""The company of the orders that a WooCommerce shop sent before this version: that of their Sales Order, or
the shop's own. Until then they named none, so a login kept to another company saw them too. An order keeps
the time of its last change, and a second run finds nothing."""

import frappe

from cetech_commerce_bridge.markets import store_values
from cetech_commerce_bridge.store_kinds import stores


def execute():
	for store in stores({}):
		frappe.db.sql(
			"""update `tabBridge Store Order` bo left join `tabSales Order` so on so.name = bo.sales_order
			set bo.order_company = coalesce(so.company, %s)
			where bo.external_instance = %s and ifnull(bo.order_company, '') = ''""",
			(store_values(store, "order_company") or None, store),
		)
