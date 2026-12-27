# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

"""Goods that came damaged or wrong: whose they are now, and the way back to the supplier.

A storekeeper turns goods down on the Purchase Receipt (Rejected Quantity), or finds them bad when a
delivery is checked and moves them to the warehouse for such goods. After that nobody had them: the
receipt said that receiving is finished, ERPNext counted a broken piece as delivered, and whoever had
asked for it waited for goods that nothing brings.

**What is counted.** The pieces of one Purchase Receipt that still stand in a warehouse for rejected
goods (ERPNext's box Is Rejected Warehouse): turned down on the receipt, or moved there in its name,
less what was sent back from there. Never more than ERPNext counts in that warehouse now, so goods that
were written off or moved away are no longer anybody's task. Goods that customers brought back are no
part of this: no Purchase Receipt accounts for them.

**Who settles them**: whoever buys. The press opens ERPNext's own return of that receipt with these
goods filled in (``send_back``). Once it is submitted ERPNext expects as many again on the Purchase
Order, and a replacement is received like any delivery.

Nothing is stored and nothing is decided here: whether the supplier replaces, credits or refuses them is
between the buyer and the supplier.
"""

import frappe
from frappe import _
from frappe.utils import flt

from cetech_commerce_bridge.guided import checking, numbers, once
from cetech_commerce_bridge.guided.checking import RECEIPT, TINY
from cetech_commerce_bridge.one_page import once_a_page

SEND_BACK = "cetech_commerce_bridge.guided.damaged.send_back"


@once_a_page
def places(company=None):
	filters = {"is_rejected_warehouse": 1, "is_group": 0, "disabled": 0}
	if company:
		filters["company"] = company
	return frappe.get_all("Warehouse", filters=filters, pluck="name", order_by="name asc")


def standing(company=None, item=None):
	"""``{Purchase Receipt: {its row: {item, warehouse, pieces, moved}}}`` of goods that came damaged or
	wrong and still stand here, the newest delivery first. ``moved``: they were taken in as good, and
	found bad afterwards."""
	where = places(company)
	if not where:
		return {}
	filters = {"warehouse": ("in", where), "actual_qty": (">", TINY)}
	if item:
		filters["item_code"] = item
	left = {
		(row.item_code, row.warehouse): flt(row.actual_qty)
		for row in frappe.get_all("Bin", filters=filters, fields=["item_code", "warehouse", "actual_qty"])
	}
	if not left:
		return {}
	rows = _turned_down(left) + _moved_there(left)
	sent = checking.sent_back({row.name for row in rows})
	receipts = {}
	# The newest first: what stands there now is counted against the last deliveries that brought it.
	for row in sorted(rows, key=lambda row: (str(row.posting_date), str(row.creation)), reverse=True):
		key, place = (row.name, row.warehouse), (row.item_code, row.warehouse)
		gone = min(sent.get(key, 0), flt(row.pieces))
		sent[key] = sent.get(key, 0) - gone
		pieces = min(flt(row.pieces) - gone, left[place])
		if pieces <= TINY:
			continue
		left[place] -= pieces
		found = receipts.setdefault(row.parent, {}).setdefault(
			row.name, frappe._dict(item=row.item_code, warehouse=row.warehouse, pieces=0, moved=0)
		)
		found.pieces += pieces
		found.moved += pieces if row.moved else 0
	return receipts


def of_receipt(name, company=None):
	return standing(company or frappe.db.get_value(RECEIPT, name, "company")).get(name) or {}


def of_orders(orders, item, company):
	"""The Purchase Receipts of these Purchase Orders whose pieces of one Item came damaged or wrong and
	are not settled: ``{Purchase Receipt: pieces}``."""
	found = standing(company, item) if orders else {}
	if not found:
		return {}
	theirs = set(
		frappe.get_all(
			"Purchase Receipt Item",
			filters={"parent": ("in", list(found)), "purchase_order": ("in", list(orders))},
			pluck="parent",
		)
	)
	return {name: sum(row.pieces for row in rows.values()) for name, rows in found.items() if name in theirs}


def begun(receipts):
	"""``{Purchase Receipt: draft return}``: a return that somebody began and did not submit."""
	if not receipts:
		return {}
	return dict(
		frappe.get_all(
			RECEIPT,
			filters={"docstatus": 0, "is_return": 1, "return_against": ("in", list(receipts))},
			fields=["return_against", "name"],
			order_by="creation desc",
			as_list=True,
		)
	)


def _turned_down(left):
	"""What the receipts themselves turned down."""
	return frappe.db.sql(
		"""select line.name, line.parent, line.item_code, line.rejected_warehouse as warehouse,
			line.rejected_qty * coalesce(nullif(line.conversion_factor, 0), 1) as pieces, 0 as moved,
			receipt.posting_date, receipt.creation
		from `tabPurchase Receipt Item` line join `tabPurchase Receipt` receipt on receipt.name = line.parent
		where receipt.docstatus = 1 and receipt.is_return = 0 and line.rejected_qty > 0
		and line.item_code in %(items)s and line.rejected_warehouse in %(places)s""",
		_named(left),
		as_dict=True,
	)


def _moved_there(left):
	"""What was moved there out of a delivery that was taken in as good, under that receipt's first row of
	the Item."""
	named = _named(left)
	moves = frappe.db.sql(
		"""select one.parent as move, one.item_code, one.t_warehouse as warehouse, one.transfer_qty as pieces,
			one.reference_purchase_receipt as receipt
		from `tabStock Entry Detail` one join `tabStock Entry` move on move.name = one.parent
		where move.docstatus = 1 and one.item_code in %(items)s and one.t_warehouse in %(places)s""",
		named,
		as_dict=True,
	)
	if not moves:
		return []
	came_by = _receipts_of(moves)
	pieces = {}
	for row in moves:
		if receipt := row.receipt or came_by.get((row.move, row.item_code)):
			key = (receipt, row.item_code, row.warehouse)
			pieces[key] = pieces.get(key, 0) + flt(row.pieces)
	if not pieces:
		return []
	first = {}
	for row in frappe.db.sql(
		"""select line.name, line.parent, line.item_code, receipt.posting_date, receipt.creation
		from `tabPurchase Receipt Item` line join `tabPurchase Receipt` receipt on receipt.name = line.parent
		where receipt.docstatus = 1 and receipt.is_return = 0 and line.parent in %(receipts)s
		and line.item_code in %(items)s order by line.idx asc""",
		{"receipts": tuple({key[0] for key in pieces}), "items": named["items"]},
		as_dict=True,
	):
		first.setdefault((row.parent, row.item_code), row)
	return [
		frappe._dict(first[(receipt, item)], warehouse=place, pieces=count, moved=1)
		for (receipt, item, place), count in pieces.items()
		if (receipt, item) in first
	]


def _receipts_of(moves):
	"""``{(Stock Entry, Item): Purchase Receipt}`` for a row somebody added by hand, which names no receipt:
	the one that the other rows of the same goods on the same move came by. Two of them, and it is unknown."""
	bare = {row.move for row in moves if not row.receipt}
	if not bare:
		return {}
	found = {}
	for move, item, receipt in frappe.get_all(
		"Stock Entry Detail",
		filters={"parent": ("in", list(bare)), "reference_purchase_receipt": ("is", "set")},
		fields=["parent", "item_code", "reference_purchase_receipt"],
		as_list=True,
	):
		found.setdefault((move, item), set()).add(receipt)
	return {key: receipts.pop() for key, receipts in found.items() if len(receipts) == 1}


def _named(left):
	return {
		"items": tuple({item for item, _place in left}),
		"places": tuple({place for _item, place in left}),
	}


# The return, filled in
# ---------------------


@frappe.whitelist()
def send_back(source_name, target_doc=None):
	"""ERPNext's own return of one Purchase Receipt, with only the goods that came damaged or wrong and
	still stand in the warehouse for them. Not saved: a person checks it, saves it and submits it."""
	from erpnext.controllers.sales_and_purchase_return import make_return_doc

	receipt = frappe.get_doc(RECEIPT, source_name)
	receipt.check_permission("read")
	frappe.has_permission(RECEIPT, "create", throw=True)
	if draft := once.draft(RECEIPT, begun([source_name]).get(source_name)):
		return draft
	found = of_receipt(source_name, receipt.company)
	if not found:
		frappe.throw(
			_("Nothing of {0} waits to go back any more: it was settled already.").format(source_name),
			title=_("Settled already"),
		)
	turned_down = {row.purchase_receipt_item: row for row in _rows(make_return_doc, source_name, True)}
	back = make_return_doc(RECEIPT, source_name)
	came = {row.name: row for row in receipt.items}
	rows = []
	for row in back.items:
		what = found.get(row.purchase_receipt_item)
		if not what:
			continue
		factor = flt(row.conversion_factor) or 1
		# Which pieces they are: the ones that stand there, by their serial numbers or batches.
		here = numbers.standing(came[row.purchase_receipt_item], what.warehouse, what.pieces)
		ready = turned_down.get(row.purchase_receipt_item)
		if ready and not what.moved and abs(-flt(ready.qty) * factor - what.pieces) <= TINY:
			# All of it was turned down on the receipt: ERPNext's own row. It names the serial numbers of the
			# good pieces, so numbered goods get their own here too.
			rows.extend([ready] if here is None else numbers.shared_out(ready, here, _goes_back))
			continue
		if abs(what.pieces / factor - round(what.pieces / factor)) > TINY:
			# Not a whole carton: counted in single pieces.
			row.update({"rate": flt(row.rate) / factor, "uom": row.stock_uom, "conversion_factor": 1})
			factor = 1
		count = -what.pieces / factor
		row.update({"qty": count, "received_qty": count, "stock_qty": -what.pieces, "rejected_qty": 0})
		row.update({"warehouse": what.warehouse, "rejected_warehouse": None})
		row.update({"rejected_serial_no": None, "rejected_serial_and_batch_bundle": None})
		rows.extend([row] if here is None else numbers.shared_out(row, here, _goes_back))
	for number, row in enumerate(rows, start=1):
		row.idx = number
	back.set("items", rows)
	back.run_method("calculate_taxes_and_totals")
	return back


def _goes_back(row, pieces):
	"""So many single pieces of a row of a return, at the price of one."""
	factor = flt(row.conversion_factor) or 1
	row.update({"rate": flt(row.rate) / factor, "uom": row.stock_uom, "conversion_factor": 1})
	row.update({"qty": -pieces, "received_qty": -pieces, "stock_qty": -pieces, "rejected_qty": 0})


def _rows(make, name, turned_down):
	return make(RECEIPT, name, return_against_rejected_qty=turned_down).items
