# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

"""The web address a store sends its messages to.

    POST /api/method/cetech_commerce_bridge.receiving.door.receive?store=<External Instance>

Anyone on the internet can reach this address, so it trusts nothing it is sent:

- A store that does not exist, is switched off, or has no receiver installed for its kind gets
  the same answer, 404, and nothing of the request is kept.
- Otherwise the receiver checks the store's signature. A message that is not genuine gets 401
  and nothing is kept.
- A genuine message is put on the incoming list and answered 200 at once. It is dealt with
  later, by the list's own round, so that the store is never kept waiting.

Since 0.14.1 a WooCommerce store's signed webhooks are taken (woocommerce/receiver.py), once a
System Manager has typed the webhook's secret on the store's connection.
"""

import frappe
from frappe.rate_limiter import rate_limit

from cetech_commerce_bridge.receiving import HOW_PUSHED, inbox
from cetech_commerce_bridge.receiving.receivers import Arrival, NotGenuine, get_receiver
from cetech_commerce_bridge.sending.outbox import system_code_of

MAX_BODY_BYTES = 1024 * 1024
TURNED_AWAY = "Nothing here takes messages from this store."


@frappe.whitelist(allow_guest=True, methods=["POST"])
@rate_limit(limit=300, seconds=60)
def receive(store=None):
	"""Take one request from a store. Answers 200, 401, 404 or 413."""
	store = (store or "").strip()
	receiver = _receiver_for(store)
	if receiver is None:
		return _answer(404, TURNED_AWAY)
	body = frappe.request.get_data(cache=False) or b""
	if len(body) > MAX_BODY_BYTES:
		return _answer(413, "This message is too large.")
	headers = {key.lower(): value for key, value in frappe.request.headers.items()}
	try:
		arrivals = receiver.read(store, headers, body)
	except NotGenuine:
		return _answer(401, "This message could not be shown to come from the store.")
	kept = []
	for arrival in arrivals or ():
		if not isinstance(arrival, Arrival):
			raise TypeError("a receiver has to return Arrival records")
		result = inbox.record_message(
			external_instance=store,
			topic=arrival.topic,
			payload=arrival.payload,
			event_id=arrival.event_id,
			business_key=arrival.business_key,
			occurred_on=arrival.occurred_on,
			how=HOW_PUSHED,
			genuine=True,
		)
		kept.append(result["name"])
	return _answer(200, "Kept.", kept=len(kept))


def _receiver_for(store):
	"""The receiver for this store, or None when the store may not send to this address."""
	if not store or len(store) > 140 or not frappe.db.exists("PIM External Instance", store):
		return None
	if not inbox.store_is_on(store):
		return None
	return get_receiver(system_code_of(store))


def _answer(status, text, **extra):
	frappe.local.response["http_status_code"] = status
	return {"status": status, "message": text, **extra}
