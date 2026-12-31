# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

"""A pack of several units at a Medusa store: a box of 50, a roll of 11 yards.

A pack is a choice (**Pack size**) of the product its single unit is sold as. It has a code and a
price of its own, and no stock of its own: Medusa counts it from the single unit's stock (an
"inventory kit": the unit's inventory item, so many required), so ten units make one pack of ten or
ten single sales, never both. An order line of a pack becomes its units on the Sales Order.

Sent only while **Send Packs of Several Units** is ticked. A pack goes only beside its own single
unit, because that is whose stock it is counted from, and only when it holds a whole number of units.
"""

import math

import frappe
from frappe.utils import cint, flt

from cetech_commerce_bridge.company_skus import whose
from cetech_commerce_bridge.medusa.stock import erpnext_item

PACK_CHOICE = "Pack size"
OFFER = "PIM Sellable Offer"


def units_in(quantity):
	"""The whole number of units in a pack, or None for one unit or a part of one."""
	quantity = flt(quantity)
	return cint(quantity) if quantity > 1 and quantity == int(quantity) else None


def sold_item(sku):
	"""``(ERPNext Item, units of it)`` a Medusa SKU stands for; ``(None, 1)`` when it stands for none."""
	item, units, _company = sold_as(sku)
	return item, units


def sold_as(sku):
	"""``(ERPNext Item, units of it, Company)`` a Medusa SKU stands for.

	The company is None unless the Item was found through a company's own SKU (PIM D73), which is
	asked only where nothing else was found: a code that found its Item before finds it the same way."""
	if item := erpnext_item(sku):
		return item, 1, None
	if not sku:
		return None, 1, None
	pack = frappe.db.get_value(OFFER, {"store_sku": sku}, ["item_code", "quantity"], as_dict=True)
	units = units_in(pack.quantity) if pack else None
	if units and pack.item_code:
		return pack.item_code, units, None
	owner = whose(sku)
	if not owner:
		return None, 1, None
	units = units_in(owner["quantity"]) if owner["pack"] else 1
	# A pack that holds a part of a unit is no number of pieces: a person looks at it.
	return (owner["item_code"], units, owner["company"]) if units else (None, 1, None)


def singles_of(listings):
	"""``{ERPNext Item: the code its single unit is sold by}`` among one product's prepared copies."""
	found = {}
	for _listing, payload in listings:
		identity = payload.get("identity") or {}
		item = (payload.get("erp_reference") or {}).get("item_code")
		sku = identity.get("store_sku") or identity.get("sku_code")
		if identity.get("single_unit") and item and sku:
			found.setdefault(item, sku)
	return found


def pack_of(payload, singles):
	"""``{"units", "counted_from"}`` of a pack that can go, else None."""
	units = units_in((payload.get("offer") or {}).get("quantity"))
	single = singles.get((payload.get("erp_reference") or {}).get("item_code"))
	if not units or not single or not (payload.get("identity") or {}).get("store_sku"):
		return None
	return {"units": units, "counted_from": single}


def pack_prices(price, steps, units):
	"""``(a pack's price, its steps)`` in one currency: so many packs cost what the same number of single
	units costs, quantity prices included.

	``price``: one unit's price. ``steps``: the unit's own (``medusa/quantity_prices.py``), which count
	units and never overlap; those returned count packs. Medusa charges the lowest price that holds, so
	the pack's own price is the dearest it ever has, and each step is below it."""
	edges = {1}
	for step in steps:
		edges.add(max(1, math.ceil(step["min_quantity"] / units)))
		if step["max_quantity"]:
			edges.add(step["max_quantity"] // units + 1)
	edges = sorted(edges)
	ranges = []
	for number, start in enumerate(edges):
		end = edges[number + 1] - 1 if number + 1 < len(edges) else None
		one = next(
			(
				step["amount"]
				for step in steps
				if step["min_quantity"] <= start * units
				and (not step["max_quantity"] or step["max_quantity"] >= start * units)
			),
			price,
		)
		amount = flt(flt(one) * units, 2)
		if ranges and ranges[-1][2] == amount:
			ranges[-1][1] = end
		else:
			ranges.append([start, end, amount])
	dearest = max(amount for _start, _end, amount in ranges)
	return dearest, [
		{**steps[0], "amount": amount, "min_quantity": start, "max_quantity": end}
		for start, end, amount in ranges
		if amount < dearest
	]


def size_words(payload):
	return str((payload.get("offer") or {}).get("display_label") or "").strip()
