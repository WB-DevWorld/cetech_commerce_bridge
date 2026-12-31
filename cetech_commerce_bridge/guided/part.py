# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

"""The part of an order that stands on the shelf is sent now, and the rest follows.

An order asked for a hammer, a tape and six pumps, and four pumps were there. The order's page offered one
Delivery Note with everything on it, which ERPNext refuses to submit, and the storekeeper had to know that
rows can be deleted from it and quantities lowered (walked on the practice shop, 28 Dec 2026). And once
that was done, the draft with the right goods on it still read "The goods are not on the shelf".

Now the press opens ERPNext's own Delivery Note with what the shelf holds for this order and nothing else
(``pack``), the draft reads that it can go, and names what follows (``of_the_draft``). The order stays on
the lists until ERPNext counts all of it as delivered, as ever. Whether the customer wants two deliveries is
for a person to ask: the card says so. No record, right, status or switch is new, and what the shelf holds
for an order is asked where it always is (``shelf.short``).
"""

import math

import frappe
from frappe import _
from frappe.utils import cint, flt

from cetech_commerce_bridge import sold_by

SALES_ORDER, NOTE = "Sales Order", "Delivery Note"
PACK = "cetech_commerce_bridge.guided.part.pack"
TINY = 1e-6
MOST_NAMED = 3


def offer(card, sales_order, lines, collects=False, only=None):
	"""Where a part of a submitted order is on the shelf, the press that makes its Delivery Note makes one of
	that part. ``lines``: what the order lacks, as ``shelf.short`` gives it. ``only``: the lines that are asked
	about, for one part of an order that goes both ways, whose press packs no other. Returns the sentence for
	the card, or None where nothing is there."""
	presses = [button for button in card.get("buttons") or [] if button.get("make_note")]
	there = _goods(sales_order.name, lines, only) if presses else []
	if not there:
		return None
	for button in presses:
		button.update(
			part=button.get("part") or PACK,
			label=_("Hand over what is there") if collects else _("Send what is there"),
			does=_(
				"It opens a new Delivery Note with {0}, and nothing else. It is a draft: nothing leaves stock yet. The rest of the order stays on the list."
			).format(_named(there)),
		)
	return (
		_("What is there can go now, if the customer wants to come twice.")
		if collects
		else _("What is there can go now, if the customer wants it in two deliveries.")
	)


def of_the_draft(note, sales_order, lines, only=None):
	"""What follows after this draft Delivery Note, in a sentence, where everything on the draft is on the
	shelf for the order. None where the draft holds more than is there."""
	left = {(row.item, row.warehouse): row.holds for row in lines}
	on_it, packed = {}, {}
	for row in frappe.get_all(
		NOTE + " Item",
		filters={"parent": note, "parenttype": NOTE, "against_sales_order": sales_order},
		fields=["so_detail", "item_code", "warehouse", "qty", "stock_qty"],
	):
		on_it[row.so_detail] = on_it.get(row.so_detail, 0) + flt(row.qty)
		place = (row.item_code, row.warehouse)
		packed[place] = packed.get(place, 0) + flt(row.stock_qty)
	if not packed or any(pieces > left.get(place, pieces) + TINY for place, pieces in packed.items()):
		return None
	follows = []
	for row in _lines(sales_order, only):
		row.now = row.wants - on_it.get(row.name, 0)
		if row.stocked and row.now > TINY:
			follows.append(row)
	return _("The rest of the order follows later: {0}.").format(_named(follows)) if follows else None


@frappe.whitelist()
def pack(source_name, target_doc=None):
	"""ERPNext's own Delivery Note from a Sales Order, not saved, with what stands on the shelf for it."""
	from cetech_commerce_bridge.guided import once, shelf

	note = once.pack(source_name, target_doc)
	lines = shelf.short([source_name]).get(source_name)
	if not note.is_new() or not lines:
		# Somebody has begun a draft, or everything is there by now.
		return note
	if not _goods(source_name, lines):
		frappe.throw(
			_(
				"Nothing of {0} is on the shelf any more. Load the page again: it says what can be done."
			).format(source_name),
			title=_("Not on the shelf any more"),
		)
	return only_what_is_there(note, source_name, lines)


def only_what_is_there(note, sales_order, lines, only=None):
	"""Take off a Delivery Note that is not saved yet what the shelf does not hold for the order. A note of
	which nothing is there stays whole: the books can be wrong."""
	if not _goods(sales_order, lines, only):
		return note
	now = {row.name: row.now for row in _to_send(sales_order, lines, only)}
	kept = []
	for row in note.items:
		quantity = min(flt(row.qty), now.get(row.so_detail, 0))
		if quantity <= TINY:
			continue
		row.qty = quantity
		row.stock_qty = quantity * (flt(row.conversion_factor) or 1)
		row.idx = len(kept) + 1
		kept.append(row)
	note.items = kept
	note.run_method("calculate_taxes_and_totals")
	return note


def _goods(sales_order, lines, only=None):
	"""The lines of an order, kept in stock, of which something goes now."""
	return [row for row in _to_send(sales_order, lines, only) if row.stocked and row.now > TINY]


def _to_send(sales_order, lines, only=None):
	"""The lines of an order that are still to go, each with ``now``: how many of its unit the shelf holds
	for the order. A line that is not kept in stock, such as a service, goes with the first goods."""
	left = {(row.item, row.warehouse): row.holds for row in lines}
	rows = _lines(sales_order, only)
	for row in rows:
		row.now, place = row.wants, (row.item_code, row.warehouse)
		if not row.stocked or place not in left:
			continue
		each = flt(row.conversion_factor) or 1
		row.now = min(row.wants, _whole(left[place] / each, row.uom, each))
		left[place] -= row.now * each
	return rows


def _lines(sales_order, only=None):
	rows = frappe.get_all(
		SALES_ORDER + " Item",
		filters={"parent": sales_order, "parenttype": SALES_ORDER, "delivered_by_supplier": 0},
		fields=[
			"name",
			*sold_by.FIELDS,
			"warehouse",
			"conversion_factor",
			"qty",
			"delivered_qty",
		],
		order_by="idx asc",
	)
	stocked = set(
		frappe.get_all(
			"Item",
			filters={"name": ("in", list({row.item_code for row in rows}) or [""]), "is_stock_item": 1},
			pluck="name",
		)
	)
	for row in rows:
		row.stocked, row.wants = row.item_code in stocked, flt(row.qty) - flt(row.delivered_qty)
	return [row for row in rows if row.wants > TINY and (only is None or row.name in only)]


def _whole(quantity, unit, each):
	"""Of what is counted whole, and of a pack, only whole ones go."""
	if each == 1 and not cint(frappe.db.get_value("UOM", unit, "must_be_whole_number")):
		return quantity
	return math.floor(quantity + TINY)


def _named(rows):
	said = [_("{0} of {1}").format(f"{flt(row.now):g}", sold_by.title(row)) for row in rows[:MOST_NAMED]]
	if len(rows) > MOST_NAMED:
		return _("{0} and {1} more").format(", ".join(said), len(rows) - MOST_NAMED)
	return _("{0} and {1}").format(", ".join(said[:-1]), said[-1]) if len(said) > 1 else said[0]
