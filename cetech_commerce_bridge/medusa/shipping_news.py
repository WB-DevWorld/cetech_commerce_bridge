# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

"""Telling a Medusa store when an order ships and when it arrives (fulfilment blueprint, 20 Dec 2026).

Off until a System Manager ticks Tell the Store When an Order Ships and Arrives on the Medusa
store's connection. It builds on what Tell the Store When an Order Is Delivered already sends: one
fulfilment per submitted Delivery Note (``medusa/fulfilment.py``). Then:

- **shipped**: when a person submits an ERPNext **Shipment** that names the Delivery Note, the
  store's fulfilment for that note is marked shipped, with the Shipment's tracking number and
  tracking address when it has them (``order.fulfillment.ship``). Medusa sends the customer no
  message of its own for this (Delivery Engine issue 285, 25 Dec 2026); a shop shows what it reads.
- **delivered**: when the Shipment's Tracking Status becomes Delivered, or a **Delivery Trip** stop
  for the Delivery Note is marked Visited, the fulfilment is marked delivered
  (``order.fulfillment.deliver``).

Each goes on the send list, so it needs Sending to This Store Is Allowed and the store set to Live,
and each Delivery Note is told once of each. The store app reads the order before writing, so a
second try never sends anything twice; a fulfilment not at the store yet is tried again later.

The ERPNext record is the one a person keeps; nothing here can stop a Shipment or a Delivery Trip
being saved or submitted. What goes wrong is written to the Error Log.
"""

import json

import frappe
from frappe import _
from frappe.utils import cint

from cetech_commerce_bridge.medusa.client import CONNECTION
from cetech_commerce_bridge.medusa.sender import DELIVER, FULFIL, SHIP
from cetech_commerce_bridge.sending import CHANGE
from cetech_commerce_bridge.sending.outbox import enqueue_change
from cetech_commerce_bridge.store_kinds import MEDUSA, kind_of

ORDER = "Bridge Store Order"
SWITCH = "tell_store_shipped"
DELIVERED = "Delivered"
SAVEPOINT = "bridge_shipping_news"


# Hooks
# -----


def on_shipment_submit(doc, method=None):
	"""Shipment, on submit: each Medusa order of its Delivery Notes is told it has shipped."""
	labels = shipment_labels(doc)
	for note in delivery_notes_of(doc):
		_safely(tell, note, SHIP, {"labels": labels, "shipment": doc.name})
	if doc.get("tracking_status") == DELIVERED:
		on_shipment_update(doc)


def on_shipment_update(doc, method=None):
	"""Shipment, after submit: when its Tracking Status is Delivered, each order is told it arrived."""
	if doc.get("tracking_status") != DELIVERED or cint(doc.get("docstatus")) != 1:
		return
	for note in delivery_notes_of(doc):
		_safely(tell, note, DELIVER, {"shipment": doc.name})


def on_delivery_trip_update(doc, method=None):
	"""Delivery Trip, on submit and after: each stop marked Visited tells its order it arrived."""
	if cint(doc.get("docstatus")) != 1:
		return
	for note in visited_notes(doc):
		_safely(tell, note, DELIVER, {"delivery_trip": doc.name})


# What the records say (no database)
# ----------------------------------


def delivery_notes_of(shipment):
	found = []
	for row in shipment.get("shipment_delivery_note") or []:
		note = (row.get("delivery_note") or "").strip()
		if note and note not in found:
			found.append(note)
	return found


def visited_notes(trip):
	found = []
	for stop in trip.get("delivery_stops") or []:
		note = (stop.get("delivery_note") or "").strip()
		if cint(stop.get("visited")) and note and note not in found:
			found.append(note)
	return found


def shipment_labels(shipment):
	"""The courier's tracking as Medusa labels: only with a tracking number and a web address."""
	number = str(shipment.get("awb_number") or "").strip()
	url = str(shipment.get("tracking_url") or "").strip()
	if not number or not url.lower().startswith(("http://", "https://")):
		return []
	return [{"tracking_number": number[:140], "tracking_url": url[:500]}]


# Onto the send list
# ------------------


def tell(delivery_note, operation, extra):
	"""Put one Delivery Note's shipped or delivered on the send list for each Medusa order it sent.

	Returns the changes listed.
	"""
	listed = []
	for order in _medusa_orders(delivery_note):
		if not cint(frappe.db.get_value(CONNECTION, order.external_instance, SWITCH)):
			continue
		made = _fulfil_change(order, delivery_note)
		if not made:
			continue
		payload = {
			"order_id": order.store_order_id,
			"delivery_note": delivery_note,
			"store_order": order.name,
			**extra,
		}
		if operation == SHIP:
			payload["lines"] = json.loads(made.payload or "{}").get("lines") or {}
		word = _("shipped") if operation == SHIP else _("delivered")
		listed.append(
			enqueue_change(
				external_instance=order.external_instance,
				operation=operation,
				business_key=f"{operation}:{order.store_order_id}:{delivery_note}"[:140],
				payload=payload,
				title=_("Order {0} at the store: {1} {2}").format(order.order_number, delivery_note, word),
				revision=1,
			)
		)
	return listed


def _fulfil_change(order, delivery_note):
	"""The fulfilment change this Delivery Note made for this order, unless it was taken back."""
	return frappe.db.get_value(
		CHANGE,
		{
			"external_instance": order.external_instance,
			"operation": FULFIL,
			"business_key": f"fulfil:{order.store_order_id}:{order.name}:{delivery_note}"[:140],
			"status": ["!=", "Cancelled"],
		},
		["name", "payload"],
		as_dict=True,
	)


def _medusa_orders(delivery_note):
	sales_orders = frappe.get_all(
		"Delivery Note Item",
		filters={"parent": delivery_note, "against_sales_order": ["is", "set"]},
		pluck="against_sales_order",
		distinct=True,
	)
	if not sales_orders or frappe.db.get_value("Delivery Note", delivery_note, "docstatus") != 1:
		return []
	orders = frappe.get_all(
		ORDER,
		filters={"sales_order": ["in", sales_orders]},
		fields=["name", "external_instance", "store_order_id", "order_number"],
	)
	return [order for order in orders if order.store_order_id and kind_of(order.external_instance) == MEDUSA]


def _safely(function, *args):
	frappe.db.savepoint(SAVEPOINT)
	try:
		function(*args)
	except Exception:
		frappe.db.rollback(save_point=SAVEPOINT)
		frappe.log_error(title=f"Bridge: telling a Medusa store about {args[0]}")
