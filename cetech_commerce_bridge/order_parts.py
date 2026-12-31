# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

"""A part of an online order carries its part of the taxes and the delivery fee, not all of them.

The store app writes a store order's taxes, delivery fee and rounding into its Sales Order as fixed
amounts, so that the total is what the customer paid. ERPNext copies a fixed amount whole onto every
Delivery Note, invoice and credit note made from the order. An order of 1,080 sent in two parts was
invoiced as 540 and 720: 180 of VAT and levies too much in the books. One of two pieces taken back
gave back the VAT and the delivery fee of both (found 25 Dec 2026 with ERPNext 16.60.0).

Here each document made from one store order takes the share that its goods have in the order, and the
one that sends or invoices the last of the goods takes what is left, so that the parts add up to what
was paid. The share goes by the goods' value before tax, not line by line. An amount that a person
changed stays. A document with goods of another order, or with goods added by hand, is left alone.

Of an order that goes both ways (``both_ways.py``) the delivery fee belongs to what is delivered: the goods
that the customer collects carry none of it, and none of it goes back when they are brought back.
"""

from collections import defaultdict

import frappe
from frappe.utils import flt

ORDER_FIELD = {"Delivery Note": "against_sales_order", "Sales Invoice": "sales_order"}
ENOUGH = 0.000001
GOODS, DELIVERED = "goods", "delivered"


def share_fixed_amounts(doc, method=None):
	"""Delivery Note and Sales Invoice ``before_validate``."""
	if doc.docstatus or doc.get("is_pos") or not any(row.charge_type == "Actual" for row in _taxes(doc)):
		return
	whole = _whole(doc)
	if not whole:
		return
	here, before = _shares(doc, whole), doc.get_doc_before_save()
	earlier = _shares(before, whole) if before else None
	if here is None:
		return
	sign = -1 if doc.get("is_return") else 1
	for row in _taxes(doc):
		full = whole.amounts.get(_key(row)) if row.charge_type == "Actual" else None
		if full is None:
			continue
		untouched = [sign * full, *([sign * _part(whole, row, earlier)] if earlier is not None else [])]
		if any(abs(flt(row.tax_amount) - amount) < 0.005 for amount in untouched):
			row.tax_amount = sign * _part(whole, row, here)


def _part(whole, row, shares):
	of = _shared_by(whole, row)
	full, share = whole.amounts[_key(row)], shares[of]
	if share + whole.shares_before[of] >= 1 - ENOUGH:
		return flt(full - whole.amounts_before.get(_key(row), 0), 2)
	return flt(full * share, 2)


def _shared_by(whole, row):
	"""Which goods an amount is shared by: all of them, or only those that are delivered."""
	return DELIVERED if DELIVERED in whole.units and row.description == whole.delivery_fee else GOODS


def _whole(doc):
	"""What the document is a part of: the store's Sales Order, or for a return the document returned."""
	if doc.get("is_return"):
		if not doc.get("return_against"):
			return None
		source, link = frappe.get_doc(doc.doctype, doc.return_against), _return_link(doc)
		order = _one_order(source)
		if not order or not _is_store_order(order):
			return None
		earlier = {"return_against": source.name, "is_return": 1}
	else:
		order = _one_order(doc)
		if not order or not _is_store_order(order):
			return None
		source, link = frappe.get_doc("Sales Order", order), "so_detail"
		earlier = {"is_return": 0}
	units = {GOODS: _units(source.items)}
	if not units[GOODS]:
		return None
	whole = frappe._dict(
		link=link,
		units=units,
		amounts=_amounts(source),
		shares_before=dict.fromkeys((GOODS, DELIVERED), 0),
		amounts_before=defaultdict(float),
	)
	_keep_the_fee_with_the_delivery(whole, source, order)
	for name in _others(doc, order, earlier):
		other = frappe.get_doc(doc.doctype, name)
		for of, share in (_shares(other, whole) or {}).items():
			whole.shares_before[of] += share
		for key, amount in _amounts(other).items():
			whole.amounts_before[key] += abs(amount) if doc.get("is_return") else amount
	if doc.get("is_return"):
		whole.amounts = {key: abs(amount) for key, amount in whole.amounts.items()}
	return whole


def _units(rows, only=None):
	"""What one unit of stock of each line is of the value of these lines together. ``only``: names of Sales
	Order lines; every other line is nothing of it."""
	rows = [row for row in rows if flt(row.stock_qty)]
	counted = [row for row in rows if only is None or (row.get("so_detail") or row.name) in only]
	total = sum(flt(row.net_amount) for row in counted)
	if total <= 0:
		return None
	units = {row.name: 0 for row in rows}
	units.update({row.name: flt(row.net_amount) / total / abs(flt(row.stock_qty)) for row in counted})
	return units


def _keep_the_fee_with_the_delivery(whole, source, order):
	from cetech_commerce_bridge import both_ways
	from cetech_commerce_bridge.woocommerce.orders import delivery_fee_label

	store_order = both_ways.order_of(order)
	both = both_ways.of_order(store_order) if store_order else None
	if not both or not both.told:
		return
	units = _units(source.items, only=both_ways.names(both, both_ways.DELIVER))
	if units:
		whole.units[DELIVERED] = units
		whole.delivery_fee = delivery_fee_label()


def _others(doc, order, filters):
	"""The submitted documents of this kind that already hold a part."""
	names = set(
		frappe.get_all(
			f"{doc.doctype} Item",
			filters={ORDER_FIELD[doc.doctype]: order, "docstatus": 1},
			pluck="parent",
		)
	) - {doc.name}
	if not names:
		return []
	return frappe.get_all(
		doc.doctype, filters={"name": ("in", list(names)), "docstatus": 1, **filters}, pluck="name"
	)


def _shares(doc, whole):
	"""The part of the whole that this document's goods are, from 0 to 1, and of the goods that are delivered.
	None when it holds other goods."""
	shares = dict.fromkeys(whole.units, 0)
	for row in doc.get("items") or []:
		line = row.get(whole.link)
		if line not in whole.units[GOODS]:
			return None
		for of, units in whole.units.items():
			shares[of] += units[line] * abs(flt(row.qty) * (flt(row.conversion_factor) or 1))
	return shares


def _amounts(doc):
	amounts = defaultdict(float)
	for row in _taxes(doc):
		if row.charge_type == "Actual":
			amounts[_key(row)] += flt(row.tax_amount)
	return amounts


def _taxes(doc):
	return doc.get("taxes") or []


def _key(row):
	return row.account_head, row.description


def _return_link(doc):
	return "dn_detail" if doc.doctype == "Delivery Note" else "sales_invoice_item"


def _one_order(doc):
	orders = {row.get(ORDER_FIELD[doc.doctype]) for row in doc.get("items") or []}
	return orders.pop() if len(orders) == 1 else None


def _is_store_order(order):
	return bool(order and frappe.db.exists("Bridge Store Order", {"sales_order": order}))
