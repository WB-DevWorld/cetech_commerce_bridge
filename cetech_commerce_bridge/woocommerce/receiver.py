# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

"""Signed webhooks from a WooCommerce store (the API rules of 14 Dec 2026: REST, events as signed
webhooks, and a "changed since" read for anything missed).

A WooCommerce webhook sends each event to the door (`receiving/door.py`) with the headers
`X-WC-Webhook-Topic` (such as ``order.updated``) and `X-WC-Webhook-Signature`: the body signed
with the webhook's secret (HMAC-SHA256, in base64). The same secret is typed by a System Manager
into the store's connection, under **Secret of the Store's Webhooks**; it is kept only there, in a
Password field.

What this receiver does:

- With no secret on the connection, nothing from the store is genuine: every message is turned
  away (401) and nothing is kept. So nothing changes until Frank makes a webhook at the shop and
  types its secret here.
- A message whose signature does not match is turned away the same way, before its body is read.
- WooCommerce's test call when a webhook is saved (`webhook_id=...`, unsigned) is answered and
  nothing is kept.
- Only orders are kept: ``order.created``, ``order.updated`` and ``order.restored``. Any other
  kind is answered and not kept. A deleted order is not acted on from a message: the next
  reading of the store's orders says what became of it.
- The same version of the same order sent twice is one message: its number on the list is the
  order's number, when it was last changed, and its status.

It reads only the connection and writes nothing; the door puts what it returns on the list.
"""

import hmac
import json
import re

from cetech_commerce_bridge.receiving import receivers
from cetech_commerce_bridge.receiving.receivers import (
	NO_SECRET,
	Arrival,
	NotGenuine,
	is_test_call,
	webhook_secret,
)
from cetech_commerce_bridge.woocommerce.orders import DROPPED

ORDER_TOPICS = ("order.created", "order.updated", "order.restored")


class Receiver:
	"""Checks a WooCommerce store's webhook signature and reads the order it carries."""

	def read(self, store, headers, body):
		body = body or b""
		topic = (headers.get("x-wc-webhook-topic") or "").strip().lower()
		signature = (headers.get("x-wc-webhook-signature") or "").strip()
		if is_test_call(headers, body):
			# WooCommerce's test call when a webhook is saved: answered, nothing kept.
			return []
		secret = webhook_secret(store)
		signed = is_signed(body, secret or NO_SECRET, signature)
		if not secret or not signed:
			raise NotGenuine
		if topic not in ORDER_TOPICS:
			return []
		try:
			record = json.loads(body)
		except ValueError as error:
			raise NotGenuine from error
		if not isinstance(record, dict) or not record.get("id"):
			return []
		# What Bring in orders never keeps is not kept from a message either.
		record = {key: value for key, value in record.items() if key not in DROPPED}
		number = str(record["id"])
		changed = record.get("date_modified_gmt") or record.get("date_modified") or ""
		return [
			Arrival(
				topic=topic,
				payload=record,
				event_id=f"order:{number}:{changed}:{record.get('status') or ''}"[:140],
				business_key=f"order:{number}",
				occurred_on=_when(changed),
			)
		]


def signature_of(body, secret):
	"""What WooCommerce puts in X-WC-Webhook-Signature for this body."""
	return receivers.signature_of(secret, body)


def is_signed(body, secret, signature):
	# As bytes: what a stranger sends may hold any character.
	return hmac.compare_digest(signature_of(body, secret).encode(), signature.encode())


def _when(value):
	"""A store's GMT time as the list keeps it, or None."""
	if not value:
		return None
	text = str(value).replace("T", " ")[:19]
	return text if re.match(r"^\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}$", text) else None
