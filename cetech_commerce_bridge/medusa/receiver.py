# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

"""Signed order webhooks from a Medusa store (item 2 of 18 Dec 2026: orders within seconds, not
once an hour).

Medusa has no webhooks of its own; the Medusa team sends them from a subscriber, in the
Standard Webhooks form (https://www.standardwebhooks.com, the ``standardwebhooks`` package
signs them). The contract is in docs/MEDUSA_WEBHOOKS.md. Each request carries:

- ``webhook-id``: the message's own number, the same when Medusa sends it again;
- ``webhook-timestamp``: when it was signed, in seconds since 1970 (UTC);
- ``webhook-signature``: ``v1,<base64 HMAC-SHA256 of "<id>.<timestamp>.<body>">``, one or more,
  separated by spaces;
- a body ``{"type": "order.placed", "data": {"id": "order_..."}}``.

The secret is typed by a System Manager in the store's connection, under **Secret of the Store's
Webhooks**, the same Password field a WooCommerce store uses. A secret written ``whsec_<base64>``
(Standard Webhooks) is used as the bytes it stands for; any other is used as typed.

What this receiver does:

- With no secret typed, nothing from the store is genuine: every message is turned away (401)
  and nothing is kept. So nothing changes until Frank types the secret.
- A message whose signature does not match, or signed more than five minutes from now, is
  turned away the same way, before its body is read.
- Only orders are kept (``ORDER_EVENTS``), and only the order's number: the handler reads the
  order itself from the store (``medusa/order_messages.py``), so a message says only *which*
  order to look at, never what it holds.
- The same message sent twice is one message: its number on the list is the ``webhook-id``.

It reads only the connection and writes nothing; the door puts what it returns on the list.
"""

import base64
import binascii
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

# Medusa's own names for what became of an order. Each is kept under ``medusa.<event>``, so that
# a WooCommerce order handler is never handed a Medusa order.
ORDER_EVENTS = ("order.placed", "order.updated", "order.canceled", "order.completed", "order.archived")
TOPIC_PREFIX = "medusa."
TOPICS = tuple(TOPIC_PREFIX + event for event in ORDER_EVENTS)
# How far a message's signing time may be from this site's clock.
TOLERANCE_SECONDS = 5 * 60
ORDER_ID = re.compile(r"^order_[A-Za-z0-9]{1,60}$")
MESSAGE_ID = re.compile(r"^[A-Za-z0-9_.:-]{1,120}$")


class Receiver:
	"""Checks a Medusa store's webhook signature and reads which order it names."""

	def read(self, store, headers, body, now=None):
		body = body or b""
		message_id = (headers.get("webhook-id") or "").strip()
		stamp = (headers.get("webhook-timestamp") or "").strip()
		signatures = (headers.get("webhook-signature") or "").strip()
		secret = secret_bytes(webhook_secret(store))
		if not secret or not message_id or not stamp or not signatures:
			raise NotGenuine
		if not MESSAGE_ID.match(message_id) or not stamp.isdigit():
			raise NotGenuine
		if abs((now if now is not None else time.time()) - int(stamp)) > TOLERANCE_SECONDS:
			raise NotGenuine
		expected = signature_of(message_id, stamp, body, secret)
		given = [part.split(",", 1)[1] for part in signatures.split() if part.startswith("v1,")]
		if not any(hmac.compare_digest(expected, one) for one in given):
			raise NotGenuine
		try:
			event = json.loads(body)
		except ValueError as error:
			raise NotGenuine from error
		if not isinstance(event, dict):
			return []
		kind = str(event.get("type") or "").strip().lower()
		data = event.get("data") if isinstance(event.get("data"), dict) else {}
		order_id = str(data.get("id") or "").strip()
		if kind not in ORDER_EVENTS or not ORDER_ID.match(order_id):
			return []
		return [
			Arrival(
				topic=TOPIC_PREFIX + kind,
				payload={"order_id": order_id, "event": kind},
				event_id=f"medusa:{message_id}"[:140],
				business_key=f"order:{order_id}",
				occurred_on=datetime.fromtimestamp(int(stamp), UTC).strftime("%Y-%m-%d %H:%M:%S"),
			)
		]


def webhook_secret(store):
	"""The secret typed on the store's connection, or None."""
	if not frappe.db.exists(CONNECTION, store):
		return None
	return get_decrypted_password(CONNECTION, store, SECRET_FIELD, raise_exception=False) or None


def secret_bytes(secret):
	"""The key the signature is made with: a ``whsec_`` secret's bytes, or the secret as typed."""
	if not secret:
		return None
	if secret.startswith("whsec_"):
		try:
			return base64.b64decode(secret[len("whsec_") :], validate=True) or None
		except (binascii.Error, ValueError):
			return None
	return secret.encode("utf-8")


def signature_of(message_id, stamp, body, secret):
	"""What Medusa puts after ``v1,`` in webhook-signature for this message."""
	signed = f"{message_id}.{stamp}.".encode() + (body or b"")
	return base64.b64encode(hmac.new(secret, signed, hashlib.sha256).digest()).decode("ascii")
