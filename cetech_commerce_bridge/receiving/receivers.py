# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

"""What a receiver is: the part that checks a message a store sent to the door is genuine.

A receiver belongs to one kind of store and lives in that store's folder. It registers in this
app's ``hooks.py``, keyed by the System Code of the store's PIM External System:

    commerce_bridge_receivers = {"woocommerce": "cetech_commerce_bridge.woocommerce.receiver.Receiver"}

Two are registered: for WooCommerce stores (woocommerce/receiver.py) and for Medusa stores
(medusa/receiver.py).

Rules for whoever writes a receiver:

- ``read(store, headers, body)`` gets the store's External Instance name, the request's headers
  (a dict) and its body (bytes). It returns a list of ``Arrival``, or raises ``NotGenuine``.
- Check the store's signature before anything else, with the store's secret kept in the store's
  connection record. A message whose signature does not match is not genuine.
- A store with no secret is refused only after its signature was checked against ``NO_SECRET``, so
  that every refused message takes about the same work.
- Read nothing from the database but the connection, and write nothing. The door puts what the
  receiver returns on the list.
- Give each arrival the store's own number for the message (``event_id``) when the store has
  one: that is how a repeat is known.
"""

import base64
import hashlib
import hmac
import re
from dataclasses import dataclass, field

import frappe
from frappe.utils.password import get_decrypted_password

HOOK = "commerce_bridge_receivers"
CONNECTION = "Bridge Store Connection"
SECRET_FIELD = "webhook_secret"
# What a signature is checked against when the store has no secret. It never makes a message genuine.
NO_SECRET = "no secret is typed"
# WooCommerce's test call when a webhook is saved: unsigned, and it names no kind of message.
TEST_CALL = re.compile(rb"^webhook_id=\d+$")


class NotGenuine(Exception):
	"""The message did not come from the store it says it came from."""


@dataclass(frozen=True)
class Arrival:
	"""One message as the receiver read it."""

	topic: str
	payload: dict = field(default_factory=dict)
	event_id: str | None = None
	business_key: str | None = None
	occurred_on: str | None = None


class NoStore:
	"""Stands in for a store that does not exist or may not send here: nothing is genuine."""

	def read(self, store, headers, body):
		signature_of(webhook_secret(store) or NO_SECRET, body)
		raise NotGenuine


def is_test_call(headers, body):
	return bool(
		not (headers.get("x-wc-webhook-topic") or "").strip()
		and not (headers.get("x-wc-webhook-signature") or "").strip()
		and TEST_CALL.match((body or b"").strip())
	)


def webhook_secret(store):
	"""The secret typed on the store's connection, or None."""
	return get_decrypted_password(CONNECTION, store, SECRET_FIELD, raise_exception=False) or None


def signature_of(secret, content):
	"""The content signed with the secret: HMAC-SHA256, in base64."""
	return base64.b64encode(hmac.new(secret.encode("utf-8"), content, hashlib.sha256).digest()).decode(
		"ascii"
	)


def registered_receivers():
	"""System code to dotted path, as this bench's apps declare them. The last one wins."""
	registered = frappe.get_hooks(HOOK) or {}
	return {code: paths[-1] for code, paths in registered.items() if paths}


def get_receiver(system_code):
	"""The receiver for one kind of store, or None when none is installed."""
	path = registered_receivers().get(system_code)
	return frappe.get_attr(path)() if path else None
