# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

"""Two people may have the same list open, and a list on the screen is as old as the last look at it.

A row that somebody else has begun or finished in the meantime was pressed again (27 Dec 2026): the credit
note for 15.00 that accounts had just booked was offered to a second person, and because nothing was left of
the 15.00 ERPNext's whole credit note opened, of 75.00. So whatever a guided press makes asks here first:

- a draft that is begun is opened, whoever began it, instead of a second one (``draft``);
- what is done already is not made again: the person reads that, and the page behind is read afresh
  (``done_already``).

The functions below do that for the presses that open ERPNext's own document. They hold no rule of their own:
ERPNext's mapping makes the document and asks for the rights.
"""

import frappe
from frappe import _
from frappe.utils import flt


def draft(doctype, name):
	"""The draft ``name`` as the answer of a guided press, or None where there is none."""
	if not name:
		return None
	doc = frappe.get_doc(doctype, name)
	doc.check_permission("read")
	return doc


def done_already(name):
	frappe.throw(
		_("Nothing is left to do here for {0}. Somebody has done it since you opened this page.").format(
			name
		),
		title=_("Done already"),
	)


# ERPNext's own documents from a press that names no other function of ours
# --------------------------------------------------------------------------

ORDER, RECEIPT, NOTE = "Purchase Order", "Purchase Receipt", "Delivery Note"
REQUEST, SALES_ORDER = "Material Request", "Sales Order"
TINY = 1e-6


@frappe.whitelist()
def receive(source_name, target_doc=None):
	"""ERPNext's own Purchase Receipt from a Purchase Order, not saved. From an order whose goods had all come
	ERPNext opened a receipt without any goods on it."""
	from erpnext.buying.doctype.purchase_order.purchase_order import make_purchase_receipt

	return receipt_begun(source_name) or make_purchase_receipt(source_name, target_doc)


def receipt_begun(order):
	"""The draft receipt somebody has begun for this Purchase Order. Refused where all of it has come."""
	about = _asked(ORDER, order, ["per_received"])
	if begun := _holding(RECEIPT, {"purchase_order": order}):
		return begun
	if flt(about.per_received) >= 100:
		done_already(order)
	return None


@frappe.whitelist()
def order(source_name, target_doc=None):
	"""ERPNext's own Purchase Order from a Material Request, not saved."""
	from erpnext.stock.doctype.material_request.material_request import make_purchase_order

	return order_begun(source_name) or make_purchase_order(source_name, target_doc)


def order_begun(request):
	"""The draft Purchase Order that holds everything of this Material Request that is still to order. Refused
	where nothing is. A draft with a part of it, for another supplier, leaves the rest to be ordered."""
	lines = still_to_order(request)
	held = frappe.get_all(
		ORDER + " Item",
		filters={"docstatus": 0, "material_request_item": ("in", lines)},
		fields=["parent", "material_request_item"],
		order_by="creation asc",
	)
	return draft(ORDER, held[0].parent) if {row.material_request_item for row in held} == set(lines) else None


def still_to_order(request):
	"""The lines of this Material Request whose goods nobody has ordered. Refused where there is none."""
	_asked(REQUEST, request, ["name"])
	lines = [
		row.name
		for row in frappe.get_all(
			REQUEST + " Item", filters={"parent": request}, fields=["name", "stock_qty", "ordered_qty"]
		)
		if flt(row.stock_qty) - flt(row.ordered_qty) > TINY
	]
	return lines or done_already(request)


@frappe.whitelist()
def pack(source_name, target_doc=None):
	"""ERPNext's own Delivery Note from a Sales Order, not saved."""
	from erpnext.selling.doctype.sales_order.sales_order import make_delivery_note

	about = _asked(SALES_ORDER, source_name, ["per_delivered"])
	if begun := _holding(NOTE, {"against_sales_order": source_name}):
		return begun
	if flt(about.per_delivered) >= 100:
		done_already(source_name)
	return make_delivery_note(source_name, target_doc)


@frappe.whitelist()
def goods_back(source_name, target_doc=None):
	"""ERPNext's own return of goods that left with a Delivery Note, not saved: of the goods the customer
	named, where somebody wrote that down on the order (guided/after_sale.py)."""
	from erpnext.stock.doctype.delivery_note.delivery_note import make_sales_return

	from cetech_commerce_bridge.guided import after_sale

	_asked(NOTE, source_name, ["name"])
	begun = frappe.db.get_value(NOTE, {"return_against": source_name, "docstatus": 0}, "name")
	return draft(NOTE, begun) or after_sale.only_what_comes_back(make_sales_return(source_name, target_doc))


def _asked(doctype, name, fields):
	frappe.has_permission(doctype, "read", name, throw=True)
	return frappe.db.get_value(doctype, name, fields, as_dict=True)


def _holding(doctype, line):
	"""The oldest draft of this kind that holds such a line."""
	return draft(
		doctype,
		frappe.db.get_value(
			doctype + " Item",
			{**line, "docstatus": 0, "parenttype": doctype},
			"parent",
			order_by="creation asc",
		),
	)
