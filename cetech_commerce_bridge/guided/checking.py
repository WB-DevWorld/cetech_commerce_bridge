# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

"""From the checking area to the shelf (27 Dec 2026).

A company may receive its goods into a warehouse where they wait until a person has counted and looked
at them: "Goods Received, To Check", known by its Warehouse Type **Receiving** (``shop_shelves.py``).
Nothing is sold from there, by no till and by no shop. Yet every page said that receiving was finished
once the Purchase Receipt was submitted, and a customer's request for those very goods read "Nothing is
on order for these goods now". The one thing left to do, moving them to the shelf, was named nowhere.

This module says which goods still wait there, by which Purchase Receipt they came, and fills in
ERPNext's own Stock Entry (Material Transfer) for a person to check, save and submit:

- **What waits** is what ERPNext's own count (Bin) holds in such a warehouse. It is shared out to the
  Purchase Receipts that brought it: what was moved out of the area in the name of a receipt is taken
  off that receipt, and the rest belongs to the newest deliveries, because older goods left first.
- **What came another way** (a cash bill with Update Stock, a Stock Entry, a stock count) belongs to no
  receipt and is one task for its warehouse.
- **Which shelf** is filled in where the records say it, and left empty where they do not: the shop or
  store the goods were asked for or ordered for, else the Item's own default warehouse in that company,
  else the one warehouse this company's tills and shops sell from. A warehouse nothing is sold from
  (``shop_shelves.why_no_shelf``) is never filled in.

Nothing is stored and nothing is moved here. The new Stock Entry is not saved until a person saves it.
"""

import frappe
from frappe import _
from frappe.utils import flt

from cetech_commerce_bridge import shop_shelves
from cetech_commerce_bridge.guided import numbers, once
from cetech_commerce_bridge.one_page import once_a_page

RECEIPT = "Purchase Receipt"
MOVE = "Stock Entry"
TRANSFER = "Material Transfer"
CONNECTION = "Bridge Store Connection"
TINY = 1e-6
# The name the suite's set-up gives the warehouse for goods that arrive damaged or wrong
# (CETECH-ERPNext, erpnext/buying/buying_setup.py). A company may have another for returns.
DAMAGED = "Damaged on Arrival"
TO_THE_SHELF = "cetech_commerce_bridge.guided.checking.to_the_shelf"
REST_TO_THE_SHELF = "cetech_commerce_bridge.guided.checking.rest_to_the_shelf"


@once_a_page
def areas(company=None):
	"""The warehouses where goods wait to be checked, of one company or of all."""
	filters = {"warehouse_type": shop_shelves.RECEIVING, "is_group": 0, "disabled": 0}
	if company:
		filters["company"] = company
	return frappe.get_all("Warehouse", filters=filters, pluck="name", order_by="name asc")


def standing(company=None, item=None):
	"""``{(item, warehouse): pieces}`` that wait to be checked now, by ERPNext's own count."""
	places = areas(company)
	if not places:
		return {}
	filters = {"warehouse": ("in", places), "actual_qty": (">", TINY)}
	if item:
		filters["item_code"] = item
	return {
		(row.item_code, row.warehouse): flt(row.actual_qty)
		for row in frappe.get_all("Bin", filters=filters, fields=["item_code", "warehouse", "actual_qty"])
	}


def waiting(company=None, item=None):
	"""What waits, by how it came: ``(receipts, rest)``.

	``receipts``: ``{Purchase Receipt: {its row: {item, warehouse, pieces}}}``, newest delivery first.
	``rest``: ``{warehouse: {item: pieces}}`` of what no receipt accounts for."""
	left = standing(company, item)
	if not left:
		return {}, {}
	rows = _received(left)
	moved = _moved_in_the_name_of({row.parent for row in rows})
	returned = sent_back({row.name for row in rows})
	receipts = {}
	for row in rows:
		# Only what went back out of this warehouse: ERPNext's own count on the row (Returned Qty) also
		# holds the damaged pieces, which never stood here (guided/damaged.py).
		came = flt(row.stock_qty) - returned.get((row.name, row.warehouse), 0)
		key = (row.parent, row.item_code, row.warehouse)
		gone = min(moved.get(key, 0), came)
		moved[key] = moved.get(key, 0) - gone
		place = (row.item_code, row.warehouse)
		pieces = min(came - gone, left.get(place, 0))
		if pieces <= TINY:
			continue
		left[place] -= pieces
		receipts.setdefault(row.parent, {})[row.name] = frappe._dict(
			item=row.item_code, warehouse=row.warehouse, pieces=pieces
		)
	rest = {}
	for (code, warehouse), pieces in left.items():
		if pieces > TINY:
			rest.setdefault(warehouse, {})[code] = pieces
	return receipts, rest


def of_receipt(name, company=None):
	"""``{row: {item, warehouse, pieces}}`` of one Purchase Receipt that still wait to be checked."""
	return waiting(company or frappe.db.get_value(RECEIPT, name, "company"))[0].get(name) or {}


def drafts(receipts):
	"""``{Purchase Receipt: draft Stock Entry}``: a move that somebody began and did not submit."""
	places = areas()
	if not receipts or not places:
		return {}
	return dict(
		frappe.db.sql(
			"""select line.reference_purchase_receipt, min(move.name)
			from `tabStock Entry Detail` line join `tabStock Entry` move on move.name = line.parent
			where move.docstatus = 0 and line.reference_purchase_receipt in %s and line.s_warehouse in %s
			group by line.reference_purchase_receipt""",
			(tuple(receipts), tuple(places)),
		)
	)


def _received(left):
	return frappe.db.sql(
		"""select line.name, line.parent, line.item_code, line.warehouse, line.stock_qty
		from `tabPurchase Receipt Item` line
		join `tabPurchase Receipt` receipt on receipt.name = line.parent
		where receipt.docstatus = 1 and receipt.is_return = 0
		and line.item_code in %s and line.warehouse in %s
		order by receipt.posting_date desc, receipt.posting_time desc, receipt.creation desc, line.idx asc""",
		(tuple({item for item, _place in left}), tuple({place for _item, place in left})),
		as_dict=True,
	)


def sent_back(rows):
	"""``{(Purchase Receipt row, warehouse): pieces}`` that went back to the supplier, by the warehouse
	they left. One row of a return may take pieces out of both, the good ones' and the damaged ones'."""
	gone = {}
	for line in (
		frappe.get_all(
			"Purchase Receipt Item",
			filters={"purchase_receipt_item": ("in", sorted(rows)), "docstatus": 1},
			fields=[
				"purchase_receipt_item as row",
				"warehouse",
				"qty",
				"rejected_warehouse",
				"rejected_qty",
				"conversion_factor",
			],
		)
		if rows
		else []
	):
		for place, count in ((line.warehouse, line.qty), (line.rejected_warehouse, line.rejected_qty)):
			if place and flt(count) < 0:
				key = (line.row, place)
				gone[key] = gone.get(key, 0) - flt(count) * (flt(line.conversion_factor) or 1)
	return gone


def _moved_in_the_name_of(receipts):
	if not receipts:
		return {}
	return {
		(receipt, item, warehouse): flt(pieces)
		for receipt, item, warehouse, pieces in frappe.db.sql(
			"""select line.reference_purchase_receipt, line.item_code, line.s_warehouse, sum(line.transfer_qty)
			from `tabStock Entry Detail` line join `tabStock Entry` move on move.name = line.parent
			where move.docstatus = 1 and line.reference_purchase_receipt in %s
			group by line.reference_purchase_receipt, line.item_code, line.s_warehouse""",
			(tuple(receipts),),
		)
	}


# The move, filled in
# -------------------


@frappe.whitelist()
def to_the_shelf(source_name, target_doc=None):
	"""A new Material Transfer with what still waits of one Purchase Receipt. ERPNext's own mapping
	makes it and asks for the rights; the rows that were moved already are left out, the shelf is filled in
	where it is known, and goods with a serial number or a batch get the ones that still stand there."""
	from erpnext.stock.doctype.purchase_receipt.purchase_receipt import make_stock_entry

	receipt = frappe.get_doc(RECEIPT, source_name)
	receipt.check_permission("read")
	if begun := once.draft(MOVE, drafts([source_name]).get(source_name)):
		return begun
	left = of_receipt(source_name, receipt.company)
	if not left:
		_nothing_waits(source_name)
	move = make_stock_entry(source_name)
	rows = []
	for came, row in zip(receipt.items, move.items, strict=True):
		found = left.get(came.name)
		if not found:
			continue
		if abs(found.pieces - flt(came.stock_qty)) > TINY:
			# A part of the row: counted in single pieces.
			_in_pieces(row, found.pieces)
		row.t_warehouse = _shelf_of_row(came, receipt.company)
		here = numbers.standing(came, found.warehouse, found.pieces)
		rows.extend([row] if here is None else numbers.shared_out(row, here, _in_pieces))
	return _filled(move, rows, receipt.company)


def _in_pieces(row, pieces):
	row.update({"qty": pieces, "transfer_qty": pieces, "uom": row.stock_uom, "conversion_factor": 1})


@frappe.whitelist()
def rest_to_the_shelf(source_name, target_doc=None):
	"""The same for goods in one checking area that no Purchase Receipt accounts for."""
	frappe.has_permission("Warehouse", doc=source_name, throw=True)
	frappe.has_permission(MOVE, "create", throw=True)
	company = frappe.db.get_value("Warehouse", source_name, "company")
	found = waiting(company)[1].get(source_name)
	if not found:
		_nothing_waits(source_name)
	move = frappe.new_doc(MOVE)
	rows = []
	for item, pieces in sorted(found.items()):
		about = frappe.db.get_value("Item", item, ["item_name", "stock_uom"], as_dict=True)
		row = move.append(
			"items",
			{
				"item_code": item,
				"item_name": about.item_name,
				"qty": pieces,
				"transfer_qty": pieces,
				"uom": about.stock_uom,
				"stock_uom": about.stock_uom,
				"conversion_factor": 1,
				"s_warehouse": source_name,
				"t_warehouse": _usual_shelf(item, company),
			},
		)
		here = numbers.standing_anyhow(item, source_name, pieces)
		rows.extend([row] if here is None else numbers.shared_out(row, here, _in_pieces))
	return _filled(move, rows, company)


def _nothing_waits(name):
	frappe.throw(
		_("Nothing of {0} waits to be checked any more: it was moved already.").format(name),
		title=_("Moved already"),
	)


def _filled(move, rows, company):
	move.update({"stock_entry_type": TRANSFER, "purpose": TRANSFER, "company": company})
	move.set("items", rows)
	# The receipt's own account would come along, and ERPNext warns about it at every submit.
	account = frappe.db.get_value("Company", company, "stock_adjustment_account")
	for number, row in enumerate(rows, start=1):
		row.idx = number
		row.expense_account = account
	# The two boxes at the top: a change of the shelf there changes it in every row, as ERPNext does.
	for box, field in (("from_warehouse", "s_warehouse"), ("to_warehouse", "t_warehouse")):
		places = {row.get(field) for row in rows}
		move.set(box, places.pop() if len(places) == 1 else None)
	# The amounts are left to the save: a rate that ERPNext cannot find would stop the form from opening.
	return move


# Which shelf
# -----------


def _shelf_of_row(row, company):
	"""Where the goods of this Purchase Receipt row were asked for, then where they usually stand."""
	asked = [
		frappe.db.get_value("Material Request Item", row.get("material_request_item"), "warehouse")
		if row.get("material_request_item")
		else None
	]
	if row.get("purchase_order_item"):
		ordered = frappe.db.get_value(
			"Purchase Order Item",
			row.purchase_order_item,
			["warehouse", "material_request_item"],
			as_dict=True,
		)
		if ordered and ordered.material_request_item:
			asked.append(
				frappe.db.get_value("Material Request Item", ordered.material_request_item, "warehouse")
			)
		asked.append(ordered.warehouse if ordered else None)
	return next((place for place in asked if _is_shelf(place, company)), None) or _usual_shelf(
		row.item_code, company
	)


def _usual_shelf(item, company):
	own = frappe.db.get_value(
		"Item Default", {"parent": item, "parenttype": "Item", "company": company}, "default_warehouse"
	)
	if _is_shelf(own, company):
		return own
	places = selling_places(company)
	return places[0] if len(places) == 1 else None


def selling_places(company):
	"""The warehouses the tills and the shops of one company sell from."""
	places = frappe.get_all(
		"POS Profile", filters={"company": company, "disabled": 0}, pluck="warehouse", distinct=True
	)
	places += frappe.get_all(
		CONNECTION, filters={"order_company": company}, pluck="order_warehouse", distinct=True
	)
	return sorted({place for place in places if _is_shelf(place, company)})


def _is_shelf(warehouse, company):
	if not warehouse:
		return False
	found = frappe.db.get_value("Warehouse", warehouse, ["company", "is_group", "disabled"], as_dict=True)
	return bool(
		found
		and found.company == company
		and not found.is_group
		and not found.disabled
		and not shop_shelves.why_no_shelf(warehouse)
	)


def damaged_place(company):
	"""The company's warehouse for goods that came damaged or wrong: the only one it has for goods that
	were turned down, or among several the one the suite's set-up made for arrivals. None where it is
	not clear which one is meant: then a person chooses."""
	found = frappe.get_all(
		"Warehouse",
		filters={"company": company, "is_rejected_warehouse": 1, "is_group": 0, "disabled": 0},
		fields=["name", "warehouse_name"],
		order_by="name asc",
	)
	if len(found) > 1:
		found = [row for row in found if row.warehouse_name == DAMAGED]
	return found[0].name if len(found) == 1 else None
