# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

"""Signed order webhooks from a Medusa store (item 2 of 18 Dec 2026: orders within seconds, not
once an hour).

Medusa has no webhooks of its own. The CETECH Medusa team sends them from a subscriber
(CETECH_Medusa PR 4: ``src/lib/bridge-webhook.ts``, docs/handover/MEDUSA-FOR-THE-BRIDGE.md
section 2), and this receiver takes exactly what it sends. Each request carries:

- ``X-Medusa-Timestamp``: when it was signed, in whole seconds since 1970 (UTC);
- ``X-Medusa-Signature``: base64 of HMAC-SHA256(secret, ``"<timestamp>.<raw body>"``);
- ``X-Medusa-Topic`` and ``X-Medusa-Event-Id``, which repeat the body's ``topic`` and ``id``;
- a body ``{"id": "<uuid>", "topic": "order.placed", "occurred_at": "...", "order": {"id":
  "order_...", ...}}``, with no names, emails or addresses.

The secret (32 characters or more at Medusa, ``BRIDGE_WEBHOOK_SECRET``) is typed by a System
Manager in the store's connection, under **Secret of the Store's Webhooks**, the same Password
field a WooCommerce store uses.

What this receiver does:

- With no secret typed, nothing from the store is genuine: every message is turned away (401)
  and nothing is kept. So nothing changes until Frank types the secret.
- A message whose signature does not match, or signed more than five minutes from now, is
  turned away the same way, before its body is read.
- Only the order events Medusa sends (``TOPICS``) are kept, and only the order's id: the handler
  reads the order itself from the store (``medusa/order_messages.py``), so a message says only
  *which* order to look at, never what it holds. The topic and the event id are taken from the
  signed body, not from the headers.
- The same message sent again (Medusa tries up to three times, with the same event id) is one
  message: its number on the list is the event id.

It reads only the connection and writes nothing; the door puts what it returns on the list.
"""

import base64
import hashlib
import hmac
import json
import re
import time
from datetime import UTC, datetime

import frappe
from frappe.utils.password import get_decrypted_password

from cetech_commerce_bridge.medusa.client import CONNECTION
from cetech_commerce_bridge.receiving.receivers import Arrival, NotGenuine

SECRET_FIELD = "webhook_secret"
# What Medusa sends (BRIDGE_TOPICS in CETECH_Medusa src/lib/bridge-webhook.ts). Each is kept under
# ``medusa.<topic>``, so that a WooCommerce order handler is never handed a Medusa order.
EVENTS = (
	"order.placed",
	"order.canceled",
	"order.completed",
	"order.archived",
	"order.fulfillment_created",
	"order.fulfillment_canceled",
	"payment.captured",
	"payment.refunded",
)
TOPIC_PREFIX = "medusa."
TOPICS = tuple(TOPIC_PREFIX + event for event in EVENTS)
# How far a message's signing time may be from this site's clock.
TOLERANCE_SECONDS = 5 * 60
ORDER_ID = re.compile(r"^order_[A-Za-z0-9]{1,60}$")
EVENT_ID = re.compile(r"^[A-Za-z0-9_.:-]{1,120}$")


class Receiver:
	"""Checks a Medusa store's webhook signature and reads which order it names."""

	def read(self, store, headers, body, now=None):
		body = body or b""
		stamp = (headers.get("x-medusa-timestamp") or "").strip()
		signature = (headers.get("x-medusa-signature") or "").strip()
		secret = webhook_secret(store)
		if not secret or not stamp or not signature or not re.match(r"^\d{1,12}$", stamp):
			raise NotGenuine
		if abs((now if now is not None else time.time()) - int(stamp)) > TOLERANCE_SECONDS:
			raise NotGenuine
		if not hmac.compare_digest(signature_of(secret, stamp, body), signature):
			raise NotGenuine
		try:
			event = json.loads(body)
		except ValueError as error:
			raise NotGenuine from error
		if not isinstance(event, dict):
			return []
		topic = str(event.get("topic") or "").strip().lower()
		event_id = str(event.get("id") or "").strip()
		order = event.get("order") if isinstance(event.get("order"), dict) else {}
		order_id = str(order.get("id") or "").strip()
		if topic not in EVENTS or not ORDER_ID.match(order_id) or not EVENT_ID.match(event_id):
			return []
		return [
			Arrival(
				topic=TOPIC_PREFIX + topic,
				payload={"order_id": order_id, "event": topic},
				event_id=f"medusa:{event_id}"[:140],
				business_key=f"order:{order_id}",
				occurred_on=datetime.fromtimestamp(int(stamp), UTC).strftime("%Y-%m-%d %H:%M:%S"),
			)
		]


def webhook_secret(store):
	"""The secret typed on the store's connection, or None."""
	if not frappe.db.exists(CONNECTION, store):
		return None
	return get_decrypted_password(CONNECTION, store, SECRET_FIELD, raise_exception=False) or None


def signature_of(secret, stamp, body):
	"""What Medusa puts in X-Medusa-Signature for this body, signed at this time."""
	signed = f"{stamp}.".encode() + (body or b"")
	return base64.b64encode(hmac.new(secret.encode("utf-8"), signed, hashlib.sha256).digest()).decode("ascii")
