# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

"""Telling a Medusa store what ERPNext delivered: a fulfilment for each submitted Delivery Note.

Off until a System Manager ticks Tell the Store When an Order Is Delivered on the Medusa store's
connection. Then, when a person submits a Delivery Note against a Sales Order made from a Medusa
store order, one change goes on the send list (``order.fulfillment.create``): the Delivery Note's
items, as the order's lines, fulfilled at the stock location the store order's part was sold from.
It is sent like every other change, only while the store is Live and its connection allows sending
(``medusa/sender.py``). Each Delivery Note is told once, so a part sent in two deliveries becomes
two fulfilments.

Why it matters: Medusa keeps its own reservation for an order until the order is fulfilled there,
and the stock figure adds that reservation back (``medusa/stock.py``). Once ERPNext has delivered,
Medusa has to let go of it, or the figure stays too high by what was delivered.

A Delivery Note cancelled while its change has not gone takes the change back. Once it has gone,
nothing is cancelled at Medusa on a guess: a comment on the store order tells a person.

A Delivery Note item the order's lines do not account for (another item, more than was ordered) is
left out, and a comment on the store order says so. This never stops a Delivery Note.

A pick-up order that a person made ready to collect was fulfilled at the store at that moment, when
its connection asks for it (``medusa/collection.py``). The Delivery Note that hands it over then makes
no second fulfilment for what the first one covered.
"""

import json

import frappe
from frappe import _
from frappe.utils import cint, flt

from cetech_commerce_bridge.medusa.client import CONNECTION, LINE_ID
from cetech_commerce_bridge.medusa.packs import sold_item
from cetech_commerce_bridge.medusa.sender import FULFIL
from cetech_commerce_bridge.sending import (
	CANCELLED,
	CHANGE,
	NEEDS_ATTENTION,
	NOT_CONFIRMED,
	SENDING,
	SENT,
	WAITING,
	WILL_RETRY,
)
from cetech_commerce_bridge.sending.outbox import enqueue_change

ORDER = "Bridge Store Order"


def tell_medusa_sent(order, delivery_note):
	"""Put what this Delivery Note sent of this store order on the send list. Returns the change, or None."""
	if not cint(frappe.db.get_value(CONNECTION, order.external_instance, "tell_store_completed")):
		return None
	record = json.loads(order.store_record or "{}")
	part = record.get("cetech_part") or {}
	# Where the store holds the goods, when another company than that location's sells them (medusa/sellers.py).
	location = part.get("held_at") or (part.get("location") or {}).get("id")
	if not location or not order.store_order_id:
		return None
	delivered = _delivered(delivery_note, order.sales_order)
	# A pick-up order a person made ready was fulfilled at the store then (medusa/collection.py): what
	# that fulfilment covered is not told a second time. With no such fulfilment, nothing changes here.
	from cetech_commerce_bridge.medusa.collection import left_to_tell

	told_before = left_to_tell(order, delivery_note, delivered)
	if not told_before and delivered:
		return None
	lines, left_over = lines_sent(record, told_before)
	if left_over:
		frappe.get_doc(ORDER, order.name).add_comment(
			"Comment",
			_(
				"The Delivery Note {0} holds {1} that this order's lines at the store do not account for. Only the rest is told to the store."
			).format(
				delivery_note, ", ".join(f"{item} x {quantity:g}" for item, quantity in left_over.items())
			),
		)
	if not lines:
		return None
	key = _key(order, delivery_note)
	return enqueue_change(
		external_instance=order.external_instance,
		operation=FULFIL,
		business_key=key,
		payload={
			"order_id": order.store_order_id,
			"location_id": location,
			"lines": lines,
			"delivery_note": delivery_note,
			"store_order": order.name,
		},
		title=_("Order {0} at the store: {1} sent").format(order.order_number, delivery_note),
		revision=1,
	)


def take_back(order, delivery_note):
	"""After a Delivery Note was cancelled: take back its change if it has not gone. Returns what was done."""
	change = frappe.db.get_value(
		CHANGE,
		{
			"external_instance": order.external_instance,
			"operation": FULFIL,
			"business_key": _key(order, delivery_note),
		},
		["name", "status"],
		as_dict=True,
		for_update=True,
	)
	if not change:
		return None
	if change.status in (WAITING, WILL_RETRY, NEEDS_ATTENTION):
		frappe.db.set_value(
			CHANGE,
			change.name,
			{
				"status": CANCELLED,
				"held_for": "",
				"next_attempt_after": None,
				"decided_by": None,
				"decided_on": frappe.utils.now_datetime(),
				"decision_note": _(
					"Taken back: the Delivery Note {0} was cancelled before this change went to the store."
				).format(delivery_note),
			},
		)
		return CANCELLED
	if change.status in (SENDING, SENT, NOT_CONFIRMED):
		frappe.get_doc(ORDER, order.name).add_comment(
			"Comment",
			_(
				"The Delivery Note {0} was cancelled after the store was told, or may have been told, what it sent. If those items did not go, cancel that fulfilment of the order in Medusa by hand."
			).format(delivery_note),
		)
		return "told"
	return None


def lines_sent(record, delivered):
	"""({Medusa line id: whole quantity}, {Item: units left over}) for what a Delivery Note sent.

	Each Item's units go to the order's lines of that Item in turn, up to what each line still has
	to send (its quantity less what Medusa had fulfilled when the order was last read). A pack counts as
	its units.
	"""
	lines = {}
	left = {item: flt(units) for item, units in delivered.items() if flt(units) > 0}
	sold = [
		(line, *sold_item(str(line.get("variant_sku") or "").strip())) for line in record.get("items") or []
	]
	# Packs first, the largest before the others: only whole packs can be told, and single units take the rest.
	for line, item, units in sorted(sold, key=lambda row: -row[2]):
		line_id = str(line.get("id") or "")
		if not item or item not in left or not LINE_ID.match(line_id):
			continue
		open_units = flt(line.get("quantity")) - flt((line.get("detail") or {}).get("fulfilled_quantity"))
		take = int(min(open_units, (left[item] + 1e-9) // units))
		if take <= 0:
			continue
		lines[line_id] = take
		left[item] -= take * units
	return lines, {item: units for item, units in left.items() if units > 1e-9}


def _delivered(delivery_note, sales_order):
	delivered = {}
	for row in frappe.get_all(
		"Delivery Note Item",
		filters={"parent": delivery_note, "against_sales_order": sales_order},
		fields=["item_code", "stock_qty"],
	):
		delivered[row.item_code] = delivered.get(row.item_code, 0) + flt(row.stock_qty)
	return delivered


def _key(order, delivery_note):
	return f"fulfil:{order.store_order_id}:{order.name}:{delivery_note}"[:140]
