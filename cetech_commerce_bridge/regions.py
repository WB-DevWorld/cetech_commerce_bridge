# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

"""Sales Region: the place a sale is made, as a tag on the draft Sales Orders the store app makes.

Frank's answer 19 (5 Dec 2026): one ERPNext company for each country where CETECH registers a
business; and for the Ghana company that sells everywhere, a way to see revenue, cost and profit for
each place. The plan of that day (`commerce_bridge_plan_2026-12-03/08_FRANK_ANSWERS_5_DEC_PLAN.md`,
section 1): keep one company and the cost centres as the shops, and add one ERPNext accounting
dimension for the place. ERPNext writes such a tag on every ledger line, beside the cost centre.

The places are `Sales Region` records. The dimension on them is made on purpose by the go-live
set-up (`dev/go_live/ghana_setup.py`), never when the app is installed or migrated: making one adds a
box to about fifty of ERPNext's record types (its hook `accounting_dimension_doctypes`; ERPNext
16.51.1, `accounting_dimension.py`).

Switched off until a market names a region: a store with no market, a market with no Sales Region, a
site where the dimension is not made or is switched off, or a table ERPNext has not given the box yet,
gets nothing written there, and nothing fails.

The store app writes no ledger record. It fills the tag only on the drafts it makes; ERPNext fills a
dimension's default only on its own screen, never on a record made by code. From the draft, ERPNext
carries the tag itself: its mapping copies it to a Delivery Note or Sales Invoice made from the order,
and its ledger lines take it from those.
"""

import frappe

REGION = "Sales Region"
DIMENSION = "Accounting Dimension"
# The draft Sales Order's tables that may carry the tag: its lines, and its delivery and tax rows.
TABLES = (("items", "Sales Order Item"), ("taxes", "Sales Taxes and Charges"))


def tag_field():
	"""The box ERPNext's accounting dimension on Sales Region adds to its record types, or None.

	None when no such dimension is made on this site, or when it is switched off in ERPNext (its
	boxes are then read-only on every form). The box's name comes from the dimension, not from this
	app: ERPNext takes it from the dimension's name when the dimension is made.
	"""
	return frappe.db.get_value(DIMENSION, {"document_type": REGION, "disabled": 0}, "fieldname") or None


def has_tag(doctype, field):
	"""Whether ERPNext has given this record type the box yet (it adds them one by one)."""
	return bool(field) and frappe.get_meta(doctype).has_field(field)


def tag_draft(sales_order, region):
	"""Put a market's region on a draft Sales Order before it is first saved.

	On the order, on each line, and on each delivery and tax row, wherever ERPNext has given that
	table the box. Returns the box's name, or None when nothing was put there.
	"""
	field = tag_field() if region else None
	if not field:
		return None
	tagged = False
	if has_tag(sales_order.doctype, field):
		sales_order.set(field, region)
		tagged = True
	for table, doctype in TABLES:
		if not has_tag(doctype, field):
			continue
		for row in sales_order.get(table) or []:
			row.set(field, region)
			tagged = True
	return field if tagged else None
