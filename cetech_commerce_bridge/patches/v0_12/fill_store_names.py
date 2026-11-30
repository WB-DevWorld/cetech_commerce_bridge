# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

"""Give each store order, store customer and price line made before it kept one its store's name.

Sales staff may not read a store's External Instance, so the store's code was all they saw, and
filtering by Store was refused. The name is kept on the record instead. A display field: this
patch does not change ``modified``.
"""

DOCTYPES = ("Bridge Store Order", "Bridge Store Customer", "Bridge Store Price Line")


def execute():
	import frappe

	for doctype in DOCTYPES:
		if not frappe.db.has_column(doctype, "store_name"):
			continue
		frappe.db.sql(
			f"""update `tab{doctype}` record
			join `tabPIM External Instance` store on store.name = record.external_instance
			set record.store_name = store.instance_name
			where ifnull(record.store_name, '') = ''"""
		)
