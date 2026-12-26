# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

"""The web address a store sends its messages to.

    POST /api/method/cetech_commerce_bridge.receiving.door.receive?store=<External Instance>

Anyone on the internet can reach this address, so it trusts nothing it is sent:

- Every message that is refused gets the same answer, 401, whatever the reason: the store does not
  exist, is switched off or takes no messages, or the message is not genuine. The reasons take
  about the same work, and nothing of the request is kept.
- A message that is too large gets 413, by its stated length where it states one, before its store
  is looked at.
- WooCommerce's unsigned test call, made when a webhook is saved, gets 200 whatever store it names,
  and nothing is kept.
- A genuine message is put on the incoming list and answered 200 at once. It is dealt with
  later, by the list's own round, so that the store is never kept waiting.

Since 0.14.1 a WooCommerce store's signed webhooks are taken (woocommerce/receiver.py), once a
System Manager has typed the webhook's secret on the store's connection.
"""

import frappe
from frappe.rate_limiter import rate_limit
from frappe.utils import cint

from cetech_commerce_bridge.receiving import HOW_PUSHED, inbox
from cetech_commerce_bridge.receiving.inbox import INSTANCE, SYSTEM
from cetech_commerce_bridge.receiving.receivers import (
	Arrival,
	NoStore,
	NotGenuine,
	get_receiver,
	is_test_call,
)

MAX_BODY_BYTES = 1024 * 1024
TOO_LARGE = "This message is too large."
TURNED_AWAY = (
	"This message was not taken. Check the store in the address, that the store is switched on, "
	"and the secret the message is signed with."
)


@frappe.whitelist(allow_guest=True, methods=["POST"])
@rate_limit(limit=300, seconds=60)
def receive(store=None):
	"""Take one request from a store. Answers 200, 401 or 413."""
	# Frappe has read a request's body before it comes here, up to the site's own limit
	# (max_file_size); the stated length is looked at first so that no more is done with it.
	if (frappe.request.content_length or 0) > MAX_BODY_BYTES:
		return _answer(413, TOO_LARGE)
	body = frappe.request.get_data(cache=False) or b""
	if len(body) > MAX_BODY_BYTES:
		return _answer(413, TOO_LARGE)
	headers = {key.lower(): value for key, value in frappe.request.headers.items()}
	if is_test_call(headers, body):
		return _answer(200, "Kept.", kept=0)
	# The address names the store. Frappe gives a method the JSON body in place of the address's own
	# values, so ``store`` is empty for every message a shop really sends.
	store = str(frappe.request.args.get("store") or store or "").strip()
	try:
		arrivals = _receiver_for(store).read(store, headers, body)
	except NotGenuine:
		return _answer(401, TURNED_AWAY)
	kept = []
	for arrival in arrivals or ():
		if not isinstance(arrival, Arrival):
			raise TypeError("a receiver has to return Arrival records")
		kept.append(_keep(store, arrival)["name"])
	return _answer(200, "Kept.", kept=len(kept))


def _keep(store, arrival):
	"""Put one message on the list. The same message at the same moment, twice, is one message.

	A transaction reads the list as it was when it began, so the second cannot see the first: it is
	put on again in a new transaction, once the first is there and nobody else is at it."""
	message = {
		"external_instance": store,
		"topic": arrival.topic,
		"payload": arrival.payload,
		"event_id": arrival.event_id,
		"business_key": arrival.business_key,
	}
	rest = {"occurred_on": arrival.occurred_on, "how": HOW_PUSHED, "genuine": True}
	try:
		return inbox.record_message(**message, **rest)
	except (frappe.DuplicateEntryError, frappe.UniqueValidationError, frappe.QueryDeadlockError):
		frappe.db.rollback()
		frappe.clear_messages()
		inbox.hold_the_same(**message)
		return inbox.record_message(**message, **rest)


def _receiver_for(store):
	"""The receiver for this store. One that refuses everything when the store may not send here.

	The same look-ups are made for every name, also for one that is no store's.
	"""
	name = store if store and len(store) <= 140 else "-"
	instance = frappe.db.get_value(INSTANCE, name, ["enabled", "external_system"], as_dict=True)
	system = frappe.db.get_value(
		SYSTEM,
		(instance and instance.external_system) or "-",
		["enabled", "system_code"],
		as_dict=True,
	)
	switched_on = instance and cint(instance.enabled) and system and cint(system.enabled)
	return (get_receiver(system.system_code) if switched_on else None) or NoStore()


def _answer(status, text, **extra):
	frappe.local.response["http_status_code"] = status
	return {"status": status, "message": text, **extra}
