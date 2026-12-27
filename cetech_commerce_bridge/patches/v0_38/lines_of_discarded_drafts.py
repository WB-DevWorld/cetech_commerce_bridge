# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

"""The lines of drafts that were discarded before this version (discarded.py). Only the records the guided
pages ask, and only lines whose own record is cancelled: a second run finds nothing."""

import frappe

RECORDS = (
	"Material Request",
	"Request for Quotation",
	"Supplier Quotation",
	"Purchase Order",
	"Purchase Receipt",
	"Purchase Invoice",
	"Stock Entry",
	"Sales Order",
	"Delivery Note",
	"Sales Invoice",
	"Delivery Trip",
	"Shipment",
	"Payment Entry",
)


def execute():
	from cetech_commerce_bridge.discarded import close_the_lines

	for doctype in RECORDS:
		lines = {field.options for field in frappe.get_meta(doctype).get_table_fields()}
		names = set()
		for child in lines:
			if frappe.get_meta(child).is_virtual:
				continue
			names |= set(
				frappe.db.sql_list(
					f"""select distinct line.parent from `tab{child}` line
					join `tab{doctype}` doc on doc.name = line.parent
					where line.parenttype = %s and line.docstatus = 0 and doc.docstatus = 2""",
					doctype,
				)
			)
		for name in names:
			close_the_lines(frappe._dict(doctype=doctype, name=name, meta=frappe.get_meta(doctype)))
