# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

"""A draft that somebody discards lets go of what it held.

Frappe has two ways to be rid of a draft: Delete, and **Discard** in the same menu, which keeps the record
and calls it cancelled. Cancelling a submitted record marks its lines as cancelled too; discarding marks the
record alone, and its lines stay drafts for ever. ERPNext and the guided pages ask the lines whether goods
stand on a draft already. So the Material Request of a discarded Purchase Order was on nobody's list any
more, and the parcels of a run that was taken back were still "on a rider's run" (seen on 27 Dec 2026).

The lines get the same mark as their record, as Frappe itself does it when a record is cancelled. Nothing
else is touched, and no figure depends on it: a draft moves no stock and no money.
"""

import frappe


def close_the_lines(doc, method=None):
	"""``on_discard`` of every record that has lines."""
	for field in doc.meta.get_table_fields():
		if frappe.get_meta(field.options).is_virtual:
			continue
		frappe.db.set_value(
			field.options,
			{"parent": doc.name, "parenttype": doc.doctype, "docstatus": 0},
			"docstatus",
			2,
			update_modified=False,
		)
