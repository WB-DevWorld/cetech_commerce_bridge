# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

"""Give each store connection made before it kept one its store's name, for the page's title.

The re-run of the test sheets of 4 Dec 2026 read the store's code in the browser tab
("sheets_market - sheets_market"). A display field: this patch does not change ``modified``.
"""

import frappe


def execute():
	if not frappe.db.has_column("Bridge Store Connection", "store_name"):
		return
	frappe.db.sql(
		"""update `tabBridge Store Connection` connection
		join `tabPIM External Instance` store on store.name = connection.external_instance
		set connection.store_name = store.instance_name
		where ifnull(connection.store_name, '') = ''"""
	)
