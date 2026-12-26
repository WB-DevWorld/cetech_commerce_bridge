# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

"""Telling a Medusa store that a pick-up order is ready to collect, and that it was handed over (D79).

Off until a System Manager ticks **Tell the Store When an Order Is Ready to Collect** on the Medusa
store's connection. A person presses Ready to Collect on the store order (``collection.py``). Then:

- **at the press**, one change goes on the send list (``order.pickup.ready``): a fulfilment at Medusa
  of what the Sales Order still has to hand over, at the stock location the order's part was sold
  from. Its metadata carries the store app's own mark (``cetech_ready_to_collect``) and, when the
  shop keeps a last day, ``cetech_collect_by`` as YYYY-MM-DD (CETECH-ERPNext issue 204). Before
  writing, the order is read, and a fulfilment already carrying that mark is taken as sent, so a
  second try never fulfils twice;
- **at the Delivery Note** that hands the goods over, no second fulfilment is made for what the
  first one covered (``left_to_tell``, used by ``medusa/fulfilment.py``). When the Sales Order is
  then delivered in full, one more change goes on the list (``order.pickup.collected``): the
  fulfilment made at the press is marked delivered, which Medusa shows as picked up.

Marking delivered needs a right the store app's key does not have at every Medusa (CETECH_Medusa
answered 403 when this was written). A refusal stays on the send list in plain words for a person;
it runs after the Delivery Note is submitted and can never stop it.

**Why the stock figure stays right.** ``medusa/stock.py`` sends, for each item at a location:
what ERPNext has free, less what is sold but not yet booked, plus what Medusa itself holds for its
orders there (``reserved_quantity``), less the buffer. So what a customer can buy at Medusa (stocked
less reserved) is what ERPNext has free less the buffer, whatever Medusa holds.

- *The press comes first, the Delivery Note later (the usual way).* Before the press the submitted
  Sales Order reserves the goods in ERPNext, and Medusa holds them too. The fulfilment takes the
  quantity off Medusa's stock and off its hold at once, so what can be bought there does not move.
  The goods still stand on the shelf in ERPNext, reserved by the Sales Order, so ERPNext's free
  figure does not move either: the next figure worked out is lower by exactly what Medusa took off,
  and the two agree. At the Delivery Note the goods leave the shelf and the Sales Order lets go of
  them in the same step: free stays as it was, and nothing more is fulfilled at Medusa.
- *The Delivery Note comes first, with no press (an order nobody made ready).* Nothing here runs:
  ``medusa/fulfilment.py`` tells the store as before.
- *The figure is worked out between the press and the fulfilment reaching Medusa.* Medusa still
  holds the goods, the figure adds that hold back, and it is the same figure as before the press.
  Once the fulfilment is there, the next round reads the lower hold and sends the lower figure.

This is why the press is only offered for a **submitted** Sales Order: a draft reserves nothing in
ERPNext, and an order Medusa shows as fulfilled is no longer counted as sold but not yet booked
(``medusa/orders.py``), so its goods would be offered twice.

Nothing is cancelled at Medusa on a guess. An order made ready and then cancelled, or a Delivery
Note cancelled after the store was told, leaves a comment for a person that says what to do there.
The customer is told by the shop, never by the store app.
"""

import json

import frappe
from frappe import _
from frappe.utils import cint, flt

from cetech_commerce_bridge.medusa.client import (
	COLLECT_BY,
	CONNECTION,
	READY_TO_COLLECT,
	AnswerLost,
	StoreRefused,
	StoreUnreachable,
)
from cetech_commerce_bridge.sending import (
	CANCELLED,
	CHANGE,
	NEEDS_ATTENTION,
	NOT_CONFIRMED,
	OUTCOME_FAILED,
	OUTCOME_NOT_CONFIRMED,
	OUTCOME_REFUSED,
	OUTCOME_SENT,
	REPLACED,
	SENDING,
	SENT,
	WAITING,
	WILL_RETRY,
)
from cetech_commerce_bridge.sending.outbox import enqueue_change
from cetech_commerce_bridge.sending.senders import SendResult

ORDER = "Bridge Store Order"
SWITCH = "tell_store_ready_to_collect"
READY = "order.pickup.ready"
COLLECTED = "order.pickup.collected"
OPERATIONS = (READY, COLLECTED)
RETRY_SECONDS = 300
# A store that says it is busy or down for a moment, and one that broke while it may have acted.
BUSY = (429, 503)
UNSURE = (500, 502, 504)


def is_on(store):
	return bool(cint(frappe.db.get_value(CONNECTION, store, SWITCH)))


# Onto the send list
# ------------------


def tell_ready(order):
	"""At the press: list the fulfilment of what is still to hand over. Returns the change, or None."""
	if not is_on(order.external_instance):
		return None
	record = json.loads(order.store_record or "{}")
	part = record.get("cetech_part") or {}
	# Where the store holds the goods, as medusa/fulfilment.py reads it.
	location = part.get("held_at") or (part.get("location") or {}).get("id")
	if not location or not order.store_order_id or not order.sales_order:
		return None
	from cetech_commerce_bridge.medusa.fulfilment import lines_sent

	waiting = still_to_hand_over(order.sales_order)
	lines, left_over = lines_sent(record, waiting)
	if not lines:
		return None
	units = {
		item: quantity - left_over.get(item, 0)
		for item, quantity in waiting.items()
		if quantity - left_over.get(item, 0) > 1e-9
	}
	key = ready_key(order)
	payload = {
		"order_id": order.store_order_id,
		"location_id": location,
		"lines": lines,
		# What the fulfilment covers, in stock units of each Item, and the Delivery Notes that were
		# already submitted: a later Delivery Note is not told again for these units.
		"units": units,
		"earlier_notes": _submitted_notes(order.sales_order),
		"ready_key": key,
		"store_order": order.name,
	}
	if order.collect_by:
		payload["collect_by"] = str(order.collect_by)
	# An order made ready again after the press was taken back (collection.not_ready_after_all) gets a
	# change of its own: 1 for the first press, as it always was, and one more for each press since.
	earlier = frappe.db.count(
		CHANGE, {"external_instance": order.external_instance, "operation": READY, "business_key": key}
	)
	return enqueue_change(
		external_instance=order.external_instance,
		operation=READY,
		business_key=key,
		payload=payload,
		title=_("Order {0} at the store: ready to collect").format(order.order_number),
		revision=1 + cint(earlier),
		replaces_older=False,
	)


def tell_collected(order, delivery_note):
	"""At the Delivery Note that hands over the last of it: list the mark. Returns the change, or None."""
	if not is_on(order.external_instance) or not order.store_order_id:
		return None
	if not ready_change(order):
		return None
	return enqueue_change(
		external_instance=order.external_instance,
		operation=COLLECTED,
		business_key=_collected_key(order, delivery_note),
		payload={
			"order_id": order.store_order_id,
			"ready_key": ready_key(order),
			"delivery_note": delivery_note,
			"store_order": order.name,
		},
		title=_("Order {0} at the store: collected").format(order.order_number),
		revision=1,
		replaces_older=False,
	)


def left_to_tell(order, delivery_note, delivered):
	"""What of a Delivery Note the store still has to be told as a fulfilment of its own.

	``delivered``: {Item: stock units} of that Delivery Note. With no fulfilment made at a press, all
	of it, unchanged. Otherwise the units that fulfilment covered are taken off, after what the other
	Delivery Notes submitted since the press already used of them.
	"""
	change = ready_change(order)
	if not change:
		return delivered
	payload = json.loads(change.payload or "{}")
	covered = {item: flt(units) for item, units in (payload.get("units") or {}).items()}
	earlier = set(payload.get("earlier_notes") or [])
	for note in _submitted_notes(order.sales_order):
		if note == delivery_note or note in earlier:
			continue
		for item, units in _note_units(note, order.sales_order).items():
			covered[item] = covered.get(item, 0) - units
	left = {}
	for item, units in delivered.items():
		rest = flt(units) - max(covered.get(item, 0), 0)
		if rest > 1e-9:
			left[item] = rest
	return left


def take_back_ready(order, why):
	"""An order that is no longer to be collected: take its fulfilment back if it has not gone.
	Returns ``Cancelled``, ``told`` when it has gone or may have, or None when there was none."""
	return _take_back(order, READY, ready_key(order), why)


def take_back_collected(order, delivery_note, why):
	"""The same for the mark that a Delivery Note listed, after that Delivery Note was cancelled."""
	return _take_back(order, COLLECTED, _collected_key(order, delivery_note), why)


def ready_change(order):
	"""The change that made, or will make, this order's fulfilment at the press, unless it was taken back."""
	return frappe.db.get_value(
		CHANGE,
		{
			"external_instance": order.external_instance,
			"operation": READY,
			"business_key": ready_key(order),
			"status": ("not in", (CANCELLED, REPLACED)),
		},
		["name", "status", "payload"],
		as_dict=True,
	)


def still_to_hand_over(sales_order):
	"""{Item: stock units} that a Sales Order has not delivered yet."""
	found = {}
	for row in frappe.get_all(
		"Sales Order Item",
		filters={"parent": sales_order, "parenttype": "Sales Order"},
		fields=["item_code", "stock_qty", "delivered_qty", "conversion_factor"],
	):
		rest = flt(row.stock_qty) - flt(row.delivered_qty) * (flt(row.conversion_factor) or 1)
		if rest > 1e-9:
			found[row.item_code] = found.get(row.item_code, 0) + rest
	return found


def ready_key(order):
	return f"pickup-ready:{order.store_order_id}:{order.name}"[:140]


# Sending (medusa/sender.py hands these over)
# -------------------------------------------


def send(writer, operation, payload):
	"""Make the fulfilment of a pick-up order that is ready, or mark it delivered. Returns a SendResult."""
	if operation == READY:
		return _guarded(_make_ready, writer, payload, "ready to collect")
	return _guarded(_mark_collected, writer, payload, "collected")


def _make_ready(writer, payload):
	order_id, key = payload.get("order_id"), payload.get("ready_key")
	lines = {line: int(quantity) for line, quantity in (payload.get("lines") or {}).items()}
	before = writer.order(order_id)
	if fulfilment_of(before, key):
		return SendResult(
			OUTCOME_SENT,
			external_reference=fulfilment_of(before, key).get("id"),
			message="The store already holds the fulfilment for this order made ready; nothing was sent again.",
		)
	if before.get("canceled_at") or before.get("status") == "canceled":
		return SendResult(
			OUTCOME_REFUSED,
			error_code="order_cancelled",
			message=(
				"The order is cancelled at the store, so it was not marked ready to collect there. "
				"Look at the order in Medusa and at its Sales Order, then Cancel this change."
			),
		)
	after = writer.create_collection_fulfilment(
		order_id, payload.get("location_id"), lines, key, payload.get("collect_by")
	)
	shown = fulfilment_of(after, key) or {}
	last_day = payload.get("collect_by")
	return SendResult(
		OUTCOME_SENT,
		external_reference=shown.get("id") or f"{order_id}@{key}"[:140],
		message=(
			f"The store shows the order as ready to collect, to be collected by {last_day}."
			if last_day
			else "The store shows the order as ready to collect. No last day was sent: the shop keeps none."
		),
	)


def _mark_collected(writer, payload):
	order_id, key = payload.get("order_id"), payload.get("ready_key")
	before = writer.order(order_id)
	fulfilment = fulfilment_of(before, key)
	if not fulfilment:
		return SendResult(
			OUTCOME_FAILED,
			error_code="no_fulfilment_yet",
			message=(
				"The store holds no fulfilment for this order made ready yet. It is tried again once that "
				"has gone."
			),
			retry_after_seconds=RETRY_SECONDS,
		)
	if fulfilment.get("canceled_at"):
		return SendResult(
			OUTCOME_REFUSED,
			error_code="fulfilment_cancelled",
			message=(
				"The fulfilment made when this order was ready was cancelled at the store, so nothing was "
				"marked as collected. Look at the order in Medusa, then Cancel this change."
			),
		)
	if fulfilment.get("delivered_at"):
		return SendResult(
			OUTCOME_SENT,
			external_reference=fulfilment.get("id"),
			message="The store already shows the order as collected; nothing was sent again.",
		)
	writer.mark_delivered(order_id, fulfilment.get("id"))
	return SendResult(
		OUTCOME_SENT,
		external_reference=fulfilment.get("id"),
		message="The store shows the order as collected.",
	)


def _guarded(action, writer, payload, word):
	"""Run one of the two, and say in plain words what a failure means for the change."""
	try:
		return action(writer, payload)
	except ValueError:
		return SendResult(
			OUTCOME_REFUSED,
			error_code="bad_collection",
			message="The change is not complete, so it was not sent.",
		)
	except StoreUnreachable as exc:
		return SendResult(
			OUTCOME_FAILED,
			error_code="unreachable",
			message=f"The store could not be reached ({exc}). Nothing was sent.",
		)
	except AnswerLost as exc:
		return SendResult(
			OUTCOME_NOT_CONFIRMED,
			error_code="answer_lost",
			message=(
				f"It went out and no answer came back ({exc}). Try again now: the store app reads the order "
				"first and sends nothing twice."
			),
		)
	except StoreRefused as exc:
		status = exc.status or 0
		if status in BUSY:
			return SendResult(
				OUTCOME_FAILED,
				error_code=f"http_{status}",
				message=f"The store is busy ({exc}). It is tried again later.",
				retry_after_seconds=RETRY_SECONDS,
			)
		if status in UNSURE:
			return SendResult(
				OUTCOME_NOT_CONFIRMED,
				error_code=f"http_{status}",
				message=f"The store broke while handling it ({exc}). Try again now: the order is read first.",
			)
		if status in (401, 403):
			return SendResult(
				OUTCOME_REFUSED,
				error_code=f"http_{status}",
				message=(
					f"The store did not let the store app's key mark the order as {word} ({exc}). Nothing changed "
					f"in ERPNext. {_what_next(word, key=True)}"
				),
			)
		return SendResult(
			OUTCOME_REFUSED,
			error_code=f"http_{status}",
			message=(
				f"The store did not mark the order as {word} ({exc}). Look at the order in Medusa: a line may "
				f"already be fulfilled, or not held at that location. {_what_next(word)}"
			),
		)


def _what_next(word, key=False):
	"""What a person does about a refusal, in steps the send list offers for a change that stopped: Try
	again now and Cancel this change. (It arrived is offered only for a change nobody is sure about.)

	Collected by hand shows on the fulfilment the store app made, so Try again now reads it and settles.
	A fulfilment a person makes in Medusa does not carry the store app's mark: the store app cannot know
	it, so that change is cancelled here and the hand-over is marked in Medusa by hand as well."""
	again = "press Try again now here: the store app reads the order first and sends nothing twice"
	if word == "collected":
		first = "Mark it in Medusa by hand (on the order, Mark as picked up)"
		if key:
			first += ", or have the key allowed to mark it"
		return f"{first}, then {again}."
	first = "Have the key allowed to make fulfilments at Medusa" if key else "Put that right in Medusa"
	return (
		f"{first}, then {again}. If you fulfil the order by hand in Medusa instead, press Cancel this "
		"change here, and mark the hand-over in Medusa by hand too: the store app does not know a "
		"fulfilment it did not make."
	)


def fulfilment_of(order, key):
	"""The fulfilment of a Medusa order that carries this ready mark, or None."""
	for fulfilment in (order or {}).get("fulfillments") or []:
		if key and ((fulfilment or {}).get("metadata") or {}).get(READY_TO_COLLECT) == key:
			return fulfilment
	return None


# Inside
# ------


def _take_back(order, operation, key, why):
	# The newest: an order made ready a second time has a change for each press.
	change = frappe.db.get_value(
		CHANGE,
		{"external_instance": order.external_instance, "operation": operation, "business_key": key},
		["name", "status"],
		as_dict=True,
		for_update=True,
		order_by="creation desc",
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
				# Taken back by the store app, not decided by a person: no one is named.
				"decided_by": None,
				"decided_on": frappe.utils.now_datetime(),
				"decision_note": why,
			},
		)
		return CANCELLED
	if change.status in (SENDING, SENT, NOT_CONFIRMED):
		return "told"
	return None


def _submitted_notes(sales_order):
	return sorted(
		set(
			frappe.get_all(
				"Delivery Note Item",
				filters={"against_sales_order": sales_order, "docstatus": 1, "parenttype": "Delivery Note"},
				pluck="parent",
			)
		)
	)


def _note_units(delivery_note, sales_order):
	found = {}
	for row in frappe.get_all(
		"Delivery Note Item",
		filters={"parent": delivery_note, "against_sales_order": sales_order},
		fields=["item_code", "stock_qty"],
	):
		found[row.item_code] = found.get(row.item_code, 0) + flt(row.stock_qty)
	return found


def _collected_key(order, delivery_note):
	return f"pickup-collected:{order.store_order_id}:{order.name}:{delivery_note}"[:140]
