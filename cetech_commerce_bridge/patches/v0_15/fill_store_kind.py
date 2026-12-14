# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

"""Give each store connection made before it kept one its Kind of Store, from its External System.

A display and routing field, fetched on save from the store's External Instance: this patch fills
it for connections saved before the field existed, and does not change ``modified``.
"""

import frappe


def execute():
	if not frappe.db.has_column("Bridge Store Connection", "store_kind"):
		return
	frappe.db.sql(
		"""update `tabBridge Store Connection` connection
		join `tabPIM External Instance` store on store.name = connection.external_instance
		set connection.store_kind = store.external_system
		where ifnull(connection.store_kind, '') = ''"""
	)
