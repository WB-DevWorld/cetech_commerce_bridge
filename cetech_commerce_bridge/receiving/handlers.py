# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

"""What a handler is, and how the worker finds the one for a kind of message.

A handler acts on one kind of message: it makes or changes the records the message calls for.
It registers in this app's ``hooks.py`` under the kind of message:

    commerce_bridge_handlers = {"order.created": "cetech_commerce_bridge.orders.handlers.order_created"}

Since 0.14.1 orders have a handler (woocommerce/order_messages.py). A message of another kind
waits on the list and says "Nothing Handles This Kind Yet".

Rules for whoever writes a handler:

- Take a dict (the message) and return a ``HandleResult``.
- Say ``Handled`` when the work is done, or when there was nothing to do; say why in ``message``.
- Say ``Failed`` when trying again can help (a record it needs is locked, a lookup timed out).
- Say ``Refused`` when the message can never be acted on as it is (it names a product nobody
  knows). The message then waits for a person.
- Write to the database as the message calls for, and nothing else. The worker saves the work
  and the message's new status together, so that a stop part way leaves neither. A handler
  that raises an error has all of its writes undone.
- Do the same work once even when handed the same message twice.
"""

from dataclasses import dataclass

import frappe

from cetech_commerce_bridge.receiving import OUTCOMES

HOOK = "commerce_bridge_handlers"


@dataclass(frozen=True)
class HandleResult:
	"""What one attempt at a message came to."""

	outcome: str
	message: str | None = None
	error_code: str | None = None
	retry_after_seconds: int | None = None

	def __post_init__(self):
		if self.outcome not in OUTCOMES:
			raise ValueError(f"unknown outcome: {self.outcome!r}")


def registered_handlers():
	"""Kind of message to dotted path, as this bench's apps declare them. The last one wins."""
	registered = frappe.get_hooks(HOOK) or {}
	return {topic: paths[-1] for topic, paths in registered.items() if paths}


def get_handler(topic):
	"""The handler for one kind of message, or None when none is installed."""
	path = registered_handlers().get(topic)
	return frappe.get_attr(path) if path else None
