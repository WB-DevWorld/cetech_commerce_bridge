# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

"""Telling the store an order's progress: Completed at the store once ERPNext has delivered it.

Off until a System Manager ticks Tell the Store When an Order Is Delivered on the store's
connection. Then, when a person submits a Delivery Note and the Sales Order made from a store order
is delivered in full, one change goes on the send list (``order.status.save``): that order's
status at the store becomes completed. It is sent like every other change, only while the store
is Live and its connection allows sending, and the sender changes nothing else about the order
(woocommerce/sender.py). Nothing is ever deleted at the store.

WooCommerce emails the customer its Completed order email when an order becomes completed.

A Delivery Note cancelled while the change has not gone yet takes the change back. Once it has
gone, nothing is sent again on a guess: a comment on the store order tells a person.

Each Delivery Note may come from Sales Orders of more than one store order; each is told once.
This never stops a Delivery Note being submitted or cancelled: what goes wrong is written to the
Error Log.
"""

import frappe
from frappe import _
from frappe.utils import cint, flt, now_datetime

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
from cetech_commerce_bridge.store_kinds import MEDUSA, kind_of
from cetech_commerce_bridge.woocommerce.client import CONNECTION
from cetech_commerce_bridge.woocommerce.sender import ORDER_STATUS

ORDER = "Bridge Store Order"
COMPLETED = "completed"
SAVEPOINT = "bridge_order_progress"


def on_delivery_note_submit(doc, method=None):
	"""Delivery Note, on submit: tell each store whose order is now delivered in full."""
	for sales_order in _sales_orders(doc):
		_safely(tell_store_delivered, sales_order, doc.name)


def on_delivery_note_cancel(doc, method=None):
	"""Delivery Note, on cancel: take back a change that has not gone, or tell a person."""
	for sales_order in _sales_orders(doc):
		_safely(take_back, sales_order, doc.name)


def tell_store_delivered(sales_order, delivery_note):
	"""Put the order's Completed on the send list, when its store asks for it. Returns the change, or None."""
	order = _store_order(sales_order)
	if order and kind_of(order.external_instance) == MEDUSA:
		# A Medusa store is told what each Delivery Note sent, as a fulfilment (medusa/fulfilment.py).
		from cetech_commerce_bridge.medusa import fulfilment

		return fulfilment.tell_medusa_sent(frappe.get_doc(ORDER, order.name), delivery_note)
	if not order or not cint(
		frappe.db.get_value(CONNECTION, order.external_instance, "tell_store_completed")
	):
		return None
	if not _delivered_in_full(sales_order):
		return None
	number = str(order.store_order_id or "").strip()
	if not number.isdigit():
		return None
	key = f"order-status:{number}"
	change = enqueue_change(
		external_instance=order.external_instance,
		operation=ORDER_STATUS,
		business_key=key,
		payload={
			"path": f"orders/{number}",
			"status": COMPLETED,
			"store_order": order.name,
			"delivery_note": delivery_note,
		},
		title=_("Order {0} at the store: completed").format(order.order_number or number),
		revision=_next_revision(order.external_instance, key),
	)
	frappe.db.set_value(ORDER, order.name, "store_told_change", change["name"], update_modified=False)
	return change


def take_back(sales_order, delivery_note):
	"""After a Delivery Note was cancelled: take back the change if it has not gone. Returns what was done."""
	order = _store_order(sales_order)
	if order and kind_of(order.external_instance) == MEDUSA:
		from cetech_commerce_bridge.medusa import fulfilment

		return fulfilment.take_back(order, delivery_note)
	if not order or not order.store_told_change or _delivered_in_full(sales_order):
		return None
	status = frappe.db.get_value(CHANGE, order.store_told_change, "status", for_update=True)
	if status in (WAITING, WILL_RETRY, NEEDS_ATTENTION):
		frappe.db.set_value(
			CHANGE,
			order.store_told_change,
			{
				"status": CANCELLED,
				"held_for": "",
				"next_attempt_after": None,
				# Taken back by the store app, not decided by a person: no one is named.
				"decided_by": None,
				"decided_on": now_datetime(),
				"decision_note": _(
					"Taken back: the Delivery Note {0} was cancelled before this change went to the store."
				).format(delivery_note),
			},
		)
		return CANCELLED
	if status in (SENDING, SENT, NOT_CONFIRMED):
		frappe.get_doc(ORDER, order.name).add_comment(
			"Comment",
			_(
				"The Delivery Note {0} was cancelled after the store was told, or may have been told, that this order is completed. If the order is not delivered, change its status at the store by hand."
			).format(delivery_note),
		)
		return "told"
	return None


# Inside
# ------


def _safely(function, sales_order, delivery_note):
	frappe.db.savepoint(SAVEPOINT)
	try:
		function(sales_order, delivery_note)
	except Exception:
		frappe.db.rollback(save_point=SAVEPOINT)
		frappe.log_error(title=f"Bridge: telling the store about {sales_order}")


def _sales_orders(doc):
	found = []
	for row in doc.get("items") or []:
		if row.get("against_sales_order") and row.against_sales_order not in found:
			found.append(row.against_sales_order)
	return found


def _store_order(sales_order):
	return frappe.db.get_value(
		ORDER,
		{"sales_order": sales_order},
		["name", "external_instance", "store_order_id", "order_number", "store_told_change"],
		as_dict=True,
	)


def _delivered_in_full(sales_order):
	row = frappe.db.get_value("Sales Order", sales_order, ["docstatus", "per_delivered"], as_dict=True)
	return bool(row and row.docstatus == 1 and flt(row.per_delivered) >= 100)


def _next_revision(store, key):
	newest = frappe.db.sql(
		f"""select max(revision) from `tab{CHANGE}`
		where external_instance = %s and operation = %s and business_key = %s""",
		(store, ORDER_STATUS, key),
	)[0][0]
	return int(newest or 0) + 1
