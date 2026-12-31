# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

"""Telling the Delivery Engine of a WooCommerce shop how an order's delivery goes (B5 to B7).

Off until a System Manager ticks **Tell the Delivery Engine How Deliveries Go** on the shop's
connection. The Delivery Engine's own REST API (``cetech-de/v1``, docs/DELIVERY_ENGINE_FIELDS.md)
must be switched on at the shop, and the connection's key must belong to a WordPress user with
``manage_shipments`` and ``update_shipment_status``. Then, for an order of that shop:

- a submitted **Delivery Note** moves its shipments to ``processing``;
- a submitted **Shipment** (a courier) first sets the carrier, tracking number and tracking link,
  then moves them to ``dispatched``; the customer's email goes out with that status, so tracking
  always goes first;
- a submitted **Delivery Trip** (our own riders) moves them to ``out_for_delivery``;
- a Delivery Trip stop marked **Visited**, or a Shipment whose Tracking Status becomes Delivered,
  moves them to ``delivered``, with the time the rider marked it (``occurred_at``) when the rider
  page recorded one.

The engine allows no skipped steps (awaiting_fulfilment, processing, dispatched, out_for_delivery
or in_transit, delivered), so each change reads the shipment first and walks it up step by step,
each step with ``expected_status`` and an Idempotency-Key of its own; a step it already passed is
left alone and nothing ever goes back. A shipment the engine
shows as delayed, failed, returned or cancelled stops for a person, as does an order with several
deliveries when ERPNext has delivered only part of it (which shipment went cannot be told). Of an order
that goes both ways (``both_ways.py``) the Delivery Note of the goods that are collected moves no delivery,
and that of the goods that are delivered moves no pick-up.

**An order the customer collects** (D79, CETECH-ERPNext issue 205) is left alone until a person
presses Ready to Collect on its store order (``collection.py``). The press moves its pick-up
shipments to ``ready_for_collection``, and the Delivery Note that hands over the last of it moves
them to ``collected``. What the engine's team wrote on 26 Dec 2026, and what is done with it:

- the word for a pick-up is ``store_pickup``, on a choice, a shipment and the order's delivery
  block; a delivery is ``delivery``;
- the steps of a pick-up are awaiting_fulfilment, processing, ready_for_collection, collected, and
  a skipped step answers 409. So ``processing`` goes first where the shipment has not had it, as
  for a delivery: each change reads the shipment and walks it up step by step;
- a shop records pick-ups only with a switch of its own at the engine. Without it a pick-up order
  has no shipment: nothing is sent, the change stops for a person in plain words and is not tried
  again by itself, and the order says so (``collection.say_not_recorded``);
- the engine keeps the last day to collect and names it to the customer. It cannot be set through
  the API, so none is sent and the store app counts none of its own for such an order: the day is
  read from ``collect_by`` in the answer to ``ready_for_collection`` (or in the shipment as read,
  when it is ready already) and kept on the order (``collection.keep_last_day``). It is read then
  and not again: a day the shop moves later is not followed.

None of this has been tried at a shop. A step the engine refuses stays on the send list in plain
words. A pick-up nobody made ready here stays with the shop, as before.

Each goes on the send list, so it also needs Sending to This Store Is Allowed and the store set to
Live. This never changes the WooCommerce order's status, payment or totals (the engine's own rule),
and nothing here can stop a Delivery Note, Shipment or Delivery Trip being saved: what goes wrong
is written to the Error Log.
"""

import re
from urllib.parse import urlsplit

import frappe
from frappe import _
from frappe.utils import cint, flt, get_datetime, get_system_timezone

from cetech_commerce_bridge import both_ways
from cetech_commerce_bridge.sending import (
	CHANGE,
	NEEDS_ATTENTION,
	NOT_CONFIRMED,
	OUTCOME_FAILED,
	OUTCOME_REFUSED,
	OUTCOME_SENT,
	SENDING,
	SENT,
	WAITING,
	WILL_RETRY,
)
from cetech_commerce_bridge.sending.outbox import enqueue_change
from cetech_commerce_bridge.sending.senders import SendResult
from cetech_commerce_bridge.store_kinds import kind_of
from cetech_commerce_bridge.woocommerce.client import (
	CONNECTION,
	AnswerLost,
	StoreRefused,
	StoreUnreachable,
)

ORDER = "Bridge Store Order"
SWITCH = "tell_engine_progress"
OPERATION = "delivery_engine.shipment.advance"
SAVEPOINT = "bridge_engine_progress"
WOOCOMMERCE = "woocommerce"
DELIVERED = "Delivered"

PROCESSING = "processing"
DISPATCHED = "dispatched"
OUT_FOR_DELIVERY = "out_for_delivery"
IN_TRANSIT = "in_transit"
DONE = "delivered"
# The engine's steps, in order. in_transit stands where out_for_delivery stands.
LADDER = ("awaiting_fulfilment", PROCESSING, DISPATCHED, OUT_FOR_DELIVERY, DONE)
TARGETS = (PROCESSING, DISPATCHED, OUT_FOR_DELIVERY, DONE)
# An order the customer collects (D79): its own steps, taken only after a person's press.
READY = "ready_for_collection"
COLLECTED = "collected"
PICKUP_LADDER = ("awaiting_fulfilment", PROCESSING, READY, COLLECTED)
PICKUP_TARGETS = (READY, COLLECTED)
# The steps the engine takes a time with (occurred_at): dispatched from its 1.0.0-m3.0-dev.42 on.
TIMED = (DISPATCHED, DONE)
DELIVERY_CHOICE = "delivery"
PICKUP_CHOICE = "store_pickup"
# Where the change that tells an order ready stands (``told_ready``), and the code of the refusal
# for a shop that holds no pick-up shipment.
TOLD = "told"
WAITS = "waits"
NO_SHIPMENT = "no_pick_up_shipment"
# What a try ended with when it certainly wrote nothing at the shop: it stopped before the first
# shipment was touched. Every other ending may have moved a shipment part of the way.
NOTHING_WRITTEN = (
	NO_SHIPMENT,
	"no_shipment_yet",
	"which_shipment",
	"bad_engine_change",
	"no_connection",
	"sending_not_allowed",
	"store_address",
)
RETRY_SECONDS = 300
NOT_A_KEY_CHARACTER = re.compile(r"[^A-Za-z0-9._:-]")


# Hooks
# -----


def on_delivery_note_submit(doc, method=None):
	"""Delivery Note, on submit: its orders' shipments are being prepared."""
	_safely(tell, doc.name, PROCESSING, {})


def on_shipment_submit(doc, method=None):
	"""Shipment, on submit: tracking first, then dispatched; delivered too when it already says so."""
	tracking = tracking_of(doc)
	for note in _notes_of_shipment(doc):
		# The moment it was submitted: the engine keeps it as the time the goods left.
		_safely(
			tell,
			note,
			DISPATCHED,
			{"tracking": tracking, "shipment": doc.name, "occurred_at": with_offset(doc.get("modified"))},
		)
	on_shipment_update(doc)


def on_shipment_update(doc, method=None):
	"""Shipment, after submit: a Tracking Status of Delivered tells the engine it arrived."""
	if doc.get("tracking_status") != DELIVERED or cint(doc.get("docstatus")) != 1:
		return
	for note in _notes_of_shipment(doc):
		# The moment a person marked it Delivered: nearer the truth than the moment the call arrives.
		_safely(tell, note, DONE, {"shipment": doc.name, "occurred_at": with_offset(doc.get("modified"))})


def on_delivery_trip_update(doc, method=None):
	"""Delivery Trip, on submit and after: out for delivery, and each Visited stop delivered."""
	if cint(doc.get("docstatus")) != 1:
		return
	for stop in doc.get("delivery_stops") or []:
		note = (stop.get("delivery_note") or "").strip()
		if not note:
			continue
		if cint(stop.get("visited")):
			_safely(tell, note, DONE, {"delivery_trip": doc.name, "occurred_at": _rider_time(doc.name, note)})
		else:
			_safely(tell, note, OUT_FOR_DELIVERY, {"delivery_trip": doc.name})


# What the records say (no database)
# ----------------------------------


def tracking_of(shipment):
	"""The carrier, tracking number and link of an ERPNext Shipment, as the engine takes them."""
	found = {}
	carrier = str(shipment.get("carrier") or "").strip()
	number = str(shipment.get("awb_number") or "").strip()
	url = str(shipment.get("tracking_url") or "").strip()
	if carrier:
		found["carrier"] = carrier[:255]
	if number:
		found["tracking_number"] = number[:191]
	parts = urlsplit(url)
	# A full http or https address without a user name or password, as the engine asks.
	if parts.scheme.lower() in ("http", "https") and parts.netloc and "@" not in parts.netloc:
		found["tracking_url"] = url[:500]
	return found


def rank(status, ladder=LADDER):
	"""Where a status stands on the engine's steps, or None when it is off them."""
	if status == IN_TRANSIT and ladder is LADDER:
		return LADDER.index(OUT_FOR_DELIVERY)
	return ladder.index(status) if status in ladder else None


def steps(current, target):
	"""The statuses to send, in order, to bring a shipment from ``current`` to ``target``.

	None when the shipment is off the steps (delayed, failed, returned, cancelled, or a status the
	store app does not know): a person decides. An empty list when it is there already or beyond.
	A delivery and a pick-up have steps of their own: a pick-up is never moved to a delivery's step,
	nor a delivery to a pick-up's.
	"""
	ladder = PICKUP_LADDER if target in PICKUP_TARGETS else LADDER
	now, goal = rank(current, ladder), rank(target, ladder)
	if now is None or goal is None:
		return None
	return [ladder[i] for i in range(now + 1, goal + 1)]


def engine_key(base, shipment, step):
	"""One Idempotency-Key for one step of one shipment of one change: the same on every try."""
	text = NOT_A_KEY_CHARACTER.sub("-", f"cb:{base}")[:100]
	return f"{text}:{int(shipment)}:{step}"[:128]


def with_offset(value):
	"""A time as RFC 3339 with the site's offset, as the engine asks for occurred_at, or None."""
	if not value:
		return None
	try:
		from zoneinfo import ZoneInfo

		moment = get_datetime(value)
		if moment.tzinfo is None:
			moment = moment.replace(tzinfo=ZoneInfo(get_system_timezone()))
		return moment.replace(microsecond=0).isoformat()
	except Exception:
		return None


# Onto the send list
# ------------------


def tell(delivery_note, target, extra):
	"""List one change per WooCommerce order of a submitted Delivery Note whose shop asks for it."""
	if target not in TARGETS:
		return []
	listed = []
	for order, sales_order in _woocommerce_orders(delivery_note):
		if not cint(frappe.db.get_value(CONNECTION, order.external_instance, SWITCH)):
			continue
		if both_ways.way_of_note(order, delivery_note) == both_ways.COLLECT:
			# The part that the customer collects, of an order whose other part is delivered: nothing of the
			# delivery has moved. The hand-over is told by collection.py.
			continue
		number = str(order.store_order_id or "").strip()
		if not number.isdigit():
			continue
		payload = {
			"order_id": int(number),
			"target": target,
			"delivery_note": delivery_note,
			"store_order": order.name,
			"whole_order": _all_is_sent(order, sales_order),
		}
		for field in ("tracking", "occurred_at", "shipment", "delivery_trip"):
			if extra.get(field):
				payload[field] = extra[field]
		listed.append(
			enqueue_change(
				external_instance=order.external_instance,
				operation=OPERATION,
				business_key=f"engine:{number}:{delivery_note}:{target}"[:140],
				payload=payload,
				title=_("Order {0} at the Delivery Engine: {1}").format(
					order.order_number or number, target.replace("_", " ")
				),
				revision=1,
				replaces_older=False,
			)
		)
	return listed


def tell_collection(order, target, delivery_note=None):
	"""List one change for a pick-up order a person made ready: ``ready_for_collection`` at the press,
	``collected`` at the Delivery Note that hands it over. Returns the change, or None.

	``order``: the store order (name, external_instance, store_order_id, order_number).
	"""
	if target not in PICKUP_TARGETS or kind_of(order.external_instance) != WOOCOMMERCE:
		return None
	if not cint(frappe.db.get_value(CONNECTION, order.external_instance, SWITCH)):
		return None
	number = str(order.store_order_id or "").strip()
	if not number.isdigit():
		return None
	payload = {"order_id": int(number), "target": target, "store_order": order.name, "whole_order": True}
	if delivery_note:
		payload["delivery_note"] = delivery_note
	key = collection_key(number, target, delivery_note)
	# An order made ready again after the press was taken back gets a change of its own: 1 for the first
	# press, as it always was, and one more for each press since.
	earlier = frappe.db.count(
		CHANGE, {"external_instance": order.external_instance, "operation": OPERATION, "business_key": key}
	)
	return enqueue_change(
		external_instance=order.external_instance,
		operation=OPERATION,
		business_key=key,
		payload=payload,
		title=_("Order {0} at the Delivery Engine: {1}").format(
			order.order_number or number, target.replace("_", " ")
		),
		revision=1 + cint(earlier),
		replaces_older=False,
	)


def collection_key(number, target, delivery_note=None):
	"""The send list's key for one such change: one for the press, one for each Delivery Note."""
	return f"engine:{number}:{delivery_note or 'collect'}:{target}"[:140]


def is_on(store):
	"""True for a WooCommerce shop whose connection asks for the Delivery Engine to be told."""
	return kind_of(store) == WOOCOMMERCE and bool(cint(frappe.db.get_value(CONNECTION, store, SWITCH)))


def ready_change(order):
	"""The newest change that tells this order ready (name, status, attempts, last_error_code), or None."""
	number = str(order.get("store_order_id") or "").strip()
	if not number:
		return None
	rows = frappe.get_all(
		CHANGE,
		filters={
			"external_instance": order.external_instance,
			"operation": OPERATION,
			"business_key": collection_key(number, READY),
		},
		fields=["name", "status", "attempts", "last_error_code"],
		order_by="creation desc",
		limit=1,
	)
	return rows[0] if rows else None


def told_ready(order):
	"""Where the newest change that tells this order ready stands, for the order's page: ``told`` once
	it has gone or may have gone, ``no_pick_up_shipment`` while it stands refused because the shop
	holds no shipment for the pick-up, ``waits`` while it is still to go, and None when there is none
	or it was taken back."""
	change = ready_change(order)
	if not change:
		return None
	if change.status in (SENT, SENDING, NOT_CONFIRMED):
		return TOLD
	if change.status == NEEDS_ATTENTION and change.last_error_code == NO_SHIPMENT:
		return NO_SHIPMENT
	return WAITS if change.status in (WAITING, WILL_RETRY, NEEDS_ATTENTION) else None


# Sending (woocommerce/sender.py hands these over)
# ------------------------------------------------


def send(writer, change):
	"""Bring each delivery shipment of the order up to the change's step. Returns a SendResult."""
	payload = change.get("payload") or {}
	target = payload.get("target")
	order_id = payload.get("order_id")
	if target not in (*TARGETS, *PICKUP_TARGETS) or not str(order_id or "").isdigit():
		return SendResult(
			OUTCOME_REFUSED,
			error_code="bad_engine_change",
			message="The change is not complete, so it was not sent.",
		)
	try:
		block = writer.engine_get(f"orders/{int(order_id)}/delivery").data or {}
	except (StoreUnreachable, StoreRefused) as exc:
		return _trouble(exc, order_id, sent=False)
	groups = [g for g in block.get("groups") or [] if isinstance(g, dict)]
	pick_up = target in PICKUP_TARGETS
	deliveries = [
		g for g in groups if g.get("fulfilment_choice") == (PICKUP_CHOICE if pick_up else DELIVERY_CHOICE)
	]
	if not deliveries and pick_up:
		return SendResult(
			OUTCOME_SENT,
			message=f"Order {order_id} has nothing to collect at the Delivery Engine (a delivery, or not its order). Nothing to tell.",
			nothing_told=True,
		)
	if not deliveries:
		return SendResult(
			OUTCOME_SENT,
			message=f"Order {order_id} has no delivery at the Delivery Engine (a pickup, or not its order). Nothing to tell.",
			nothing_told=True,
		)
	shipments = [ref for g in deliveries for ref in g.get("shipments") or [] if isinstance(ref, dict)]
	if not shipments and pick_up:
		return _no_pick_up_shipment(payload, order_id, target)
	if not shipments:
		return SendResult(
			OUTCOME_FAILED,
			error_code="no_shipment_yet",
			message=f"The Delivery Engine has made no shipment for order {order_id} yet. It is tried again later.",
			retry_after_seconds=RETRY_SECONDS,
		)
	if len(shipments) > 1 and not payload.get("whole_order"):
		return SendResult(
			OUTCOME_REFUSED,
			error_code="which_shipment",
			message=(
				f"Order {order_id} has {len(shipments)} deliveries at the Delivery Engine and ERPNext has delivered "
				"only part of it, so which one went cannot be told. Set them in WordPress, then Cancel this change."
			),
		)
	said, days = [], []
	for ref in shipments:
		result = _advance(writer, change, int(ref.get("id")), target, payload, days)
		if result.outcome != OUTCOME_SENT:
			return result
		said.append(result.message)
	if target == READY:
		said.append(_keep_last_day(payload, days))
	return SendResult(OUTCOME_SENT, external_reference=str(order_id), message=" ".join(said))


def _no_pick_up_shipment(payload, order_id, target):
	"""A pick-up order for which the engine holds no shipment: the shop does not record pick-ups."""
	if target == COLLECTED:
		return SendResult(
			OUTCOME_SENT,
			message=(
				f"The Delivery Engine has no shipment for the pick-up of order {order_id}: the shop does not "
				"record pick-ups. Nothing to tell."
			),
			nothing_told=True,
		)
	_aside(_say_not_recorded, payload.get("store_order"))
	return SendResult(
		OUTCOME_REFUSED,
		error_code=NO_SHIPMENT,
		# Short, because the send list keeps 240 characters of a refusal; the page says the rest.
		message=(
			f"Nothing was sent: the Delivery Engine has no shipment for the pick-up of order {order_id}, because "
			"the shop does not record pick-ups there. Tell the customer yourself that the order is ready, then "
			"Cancel this change."
		),
	)


def _say_not_recorded(store_order):
	from cetech_commerce_bridge import collection

	collection.say_not_recorded(store_order)


def _keep_last_day(payload, days):
	"""Keep the day the engine named on the order, and say in the change's words what came of it."""
	from cetech_commerce_bridge import collection

	day = _aside(collection.keep_last_day, payload.get("store_order"), days)
	if day:
		return f"The Delivery Engine says the last day to collect is {day}."
	return "The Delivery Engine named no last day to collect."


def _aside(function, *args):
	"""Something written here beside the change. The shop has its answer by now, so a fault in it is
	written to the Error Log and never undoes or stops the change."""
	frappe.db.savepoint(SAVEPOINT)
	try:
		return function(*args)
	except Exception:
		frappe.db.rollback(save_point=SAVEPOINT)
		frappe.log_error(title="Bridge: keeping what the Delivery Engine answered")
		return None


def _advance(writer, change, shipment, target, payload, days):
	try:
		now = writer.engine_get(f"shipments/{shipment}").data or {}
	except (StoreUnreachable, StoreRefused) as exc:
		return _trouble(exc, payload.get("order_id"), sent=False)
	current = str(now.get("status") or "")
	todo = steps(current, target)
	if todo is None:
		return SendResult(
			OUTCOME_REFUSED,
			error_code="engine_status",
			message=(
				f"The Delivery Engine shows shipment {now.get('shipment_number') or shipment} as "
				f"{now.get('status_label') or current or 'no status'}, so it was not moved to {target}. "
				"Look at it in WordPress, then Cancel this change."
			),
		)
	if target == READY and current == READY:
		# Ready already (made so in WordPress, or told at a try whose answer was lost): its day is read.
		days.append(now.get("collect_by"))
	base = change.get("idempotency_key") or change.get("name") or ""
	tracking = payload.get("tracking") or {}
	changed = {field: value for field, value in tracking.items() if (now.get(field) or "") != value}
	if changed:
		body = dict(changed)
		for field in changed:
			body[f"expected_{field}"] = now.get(field)
		try:
			writer.engine_post(f"shipments/{shipment}/tracking", body, engine_key(base, shipment, "tracking"))
		except (StoreUnreachable, StoreRefused, AnswerLost) as exc:
			return _trouble(exc, payload.get("order_id"), sent=True)
	for step in todo:
		body = {"status": step, "expected_status": current}
		# The time belongs to the step the change is about: never a rider's delivery time on dispatched.
		if step == target and step in TIMED and payload.get("occurred_at"):
			body["occurred_at"] = payload["occurred_at"]
		key = engine_key(base, shipment, step)
		try:
			try:
				answer = writer.engine_post(f"shipments/{shipment}/status", body, key)
			except StoreRefused as exc:
				# An engine older than 1.0.0-m3.0-dev.42 takes no time with dispatched and says so; the
				# step itself matters more than its time, and a refused write frees its key.
				if step != DISPATCHED or "occurred_at" not in body or not _time_refused(exc):
					raise
				body.pop("occurred_at")
				answer = writer.engine_post(f"shipments/{shipment}/status", body, key)
		except (StoreUnreachable, StoreRefused, AnswerLost) as exc:
			return _trouble(exc, payload.get("order_id"), sent=True)
		current = step
		if step == READY:
			said = getattr(answer, "data", None)
			days.append(said.get("collect_by") if isinstance(said, dict) else None)
	if not todo and not changed:
		words = f"Shipment {now.get('shipment_number') or shipment} is already {current}."
	else:
		words = f"Shipment {now.get('shipment_number') or shipment} is now {current}."
	return SendResult(OUTCOME_SENT, external_reference=str(shipment), message=words)


def _time_refused(exc):
	return getattr(exc, "status", 0) == 400 and "occurred_at" in str(exc)


def _trouble(exc, order_id, sent):
	"""What a failed read or write of the Delivery Engine means for the change."""
	if isinstance(exc, StoreUnreachable | AnswerLost):
		# Every write carries its own Idempotency-Key, so a try again never does anything twice.
		return SendResult(
			OUTCOME_FAILED,
			error_code="unreachable" if isinstance(exc, StoreUnreachable) else "answer_lost",
			message=f"The shop did not answer ({exc}). It is tried again later; nothing is done twice.",
			retry_after_seconds=RETRY_SECONDS,
		)
	status = getattr(exc, "status", 0)
	if status in (409, 429, 500, 502, 503, 504):
		return SendResult(
			OUTCOME_FAILED,
			error_code=f"engine_{status}",
			message=(
				"Someone changed the shipment at the same moment, or the shop is busy. It is read again and "
				"tried again later."
			),
			retry_after_seconds=60 if status == 409 else RETRY_SECONDS,
		)
	if status == 404:
		message = (
			f"The shop answered that order {order_id} or its shipment is not there, or the Delivery Engine's REST "
			"API is switched off at the shop (it needs package 1.0.0-m3.0-dev.9 or later)."
		)
	elif status in (401, 403):
		message = (
			"The shop refused the key: its WordPress user needs manage_shipments and update_shipment_status, "
			"and the key needs Read and Write."
		)
	else:
		message = f"The Delivery Engine refused the change ({exc})."
	return SendResult(OUTCOME_REFUSED, error_code=f"engine_{status or 'refused'}", message=message)


# Inside
# ------


def _notes_of_shipment(shipment):
	found = []
	for row in shipment.get("shipment_delivery_note") or []:
		note = (row.get("delivery_note") or "").strip()
		if note and note not in found:
			found.append(note)
	return found


def _woocommerce_orders(delivery_note):
	if frappe.db.get_value("Delivery Note", delivery_note, "docstatus") != 1:
		return []
	sales_orders = frappe.get_all(
		"Delivery Note Item",
		filters={"parent": delivery_note, "against_sales_order": ["is", "set"]},
		pluck="against_sales_order",
		distinct=True,
	)
	found = []
	for sales_order in sales_orders:
		order = frappe.db.get_value(
			ORDER,
			{"sales_order": sales_order},
			["name", "external_instance", "store_order_id", "order_number", "sales_order", "store_record"],
			as_dict=True,
		)
		if order and kind_of(order.external_instance) == WOOCOMMERCE:
			found.append((order, sales_order))
	return found


def _all_is_sent(order, sales_order):
	"""Whether everything that is delivered has left: of an order that goes both ways, its delivered part."""
	both = both_ways.of_order(order)
	if both and both.told:
		return not both_ways.is_open(both, both_ways.DELIVER)
	return _delivered_in_full(sales_order)


def _delivered_in_full(sales_order):
	row = frappe.db.get_value("Sales Order", sales_order, ["docstatus", "per_delivered"], as_dict=True)
	return bool(row and row.docstatus == 1 and flt(row.per_delivered) >= 100)


def _rider_time(delivery_trip, delivery_note):
	"""When the rider page marked this drop delivered (dispatch/rider.py), as the engine takes it."""
	if not frappe.db.exists("DocType", "Bridge Dispatch Run Stop"):
		return None
	when = frappe.db.get_value(
		"Bridge Dispatch Run Stop",
		{"parent": delivery_trip, "parenttype": "Bridge Dispatch Run", "delivery_note": delivery_note},
		"delivered_on",
	)
	return with_offset(when)


def _safely(function, *args):
	frappe.db.savepoint(SAVEPOINT)
	try:
		function(*args)
	except Exception:
		frappe.db.rollback(save_point=SAVEPOINT)
		frappe.log_error(title=f"Bridge: telling the Delivery Engine about {args[0]}")
