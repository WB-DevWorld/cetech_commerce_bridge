# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

"""What a receiver is: the part that checks a message a store sent to the door is genuine.

A receiver belongs to one kind of store and lives in that store's folder. It registers in this
app's ``hooks.py``, keyed by the System Code of the store's PIM External System:

    commerce_bridge_receivers = {"woocommerce": "cetech_commerce_bridge.woocommerce.receiver.Receiver"}

No receiver is registered in this version: the door turns every message away, and keeps
nothing of it.

Rules for whoever writes a receiver:

- ``read(store, headers, body)`` gets the store's External Instance name, the request's headers
  (a dict) and its body (bytes). It returns a list of ``Arrival``, or raises ``NotGenuine``.
- Check the store's signature before anything else, with the store's secret kept in the store's
  connection record. A message whose signature does not match is not genuine.
- Read nothing from the database but the connection, and write nothing. The door puts what the
  receiver returns on the list.
- Give each arrival the store's own number for the message (``event_id``) when the store has
  one: that is how a repeat is known.
"""

from dataclasses import dataclass, field

import frappe

HOOK = "commerce_bridge_receivers"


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


def registered_receivers():
	"""System code to dotted path, as this bench's apps declare them. The last one wins."""
	registered = frappe.get_hooks(HOOK) or {}
	return {code: paths[-1] for code, paths in registered.items() if paths}


def get_receiver(system_code):
	"""The receiver for one kind of store, or None when none is installed."""
	path = registered_receivers().get(system_code)
	return frappe.get_attr(path)() if path else None
