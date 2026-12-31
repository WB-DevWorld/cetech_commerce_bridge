# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

"""What a sender is, and how the worker finds the one for a store.

A sender takes one change and says what came of it. It belongs to one kind of store and lives
in that store's folder. It registers in this app's ``hooks.py``:

    commerce_bridge_senders = {"woocommerce": "cetech_commerce_bridge.woocommerce.sender.Sender"}

The key is the System Code of the store's PIM External System. The WooCommerce sender is the
first (0.6.0). It sends nothing until the store's connection allows it and the store is Live.

Rules for whoever writes a sender:

- Say ``Sent`` only when the store has confirmed the change.
- Say ``Failed`` when it certainly did not go through and trying again can help (the store was
  busy, the line dropped before anything was sent).
- Say ``Refused`` when the store said no and trying again would give the same answer.
- Say ``Not Confirmed`` whenever the change may have arrived but no answer came back. The send
  list then stops and asks a person, and never sends the same change twice by guessing.
- Write nothing to the database. The worker records the result.
- What has to be read, and perhaps written here, before a change goes stands in ``look_first(change,
  commit)``, which a sender may have. It is asked before the change is taken and may save; it returns None,
  or the ``SendResult`` to write down in place of sending.
- Give up well within fifteen minutes. A change that is still Sending after that is taken to
  have lost its worker and becomes Not Confirmed.
"""

from dataclasses import dataclass
from typing import Protocol

import frappe

from cetech_commerce_bridge.sending import OUTCOMES

HOOK = "commerce_bridge_senders"


@dataclass(frozen=True)
class SendResult:
	"""What one attempt came to."""

	outcome: str
	external_reference: str | None = None
	error_code: str | None = None
	message: str | None = None
	retry_after_seconds: int | None = None
	# The store's numbers for other PIM records the change made there, such as its pictures:
	# dicts of doctype, name, entity_type and reference. Kept in the PIM when the change is Sent.
	more_references: tuple = ()
	# Addresses in the public picture store that the shop shows from now on (picture_store/cleaning.py).
	files_shown: tuple = ()
	# True for a change that was closed without a word to the shop, because there was nothing to say to
	# it. The change counts as Sent, so that what waits behind it goes on; its page and the send list
	# say that nothing was sent, with ``message`` as the reason.
	nothing_told: bool = False
	# True when the store did not have the record and has just made it, not yet on sale
	# (woocommerce/arrivals.py).
	created: bool = False

	def __post_init__(self):
		if self.outcome not in OUTCOMES:
			raise ValueError(f"unknown outcome: {self.outcome!r}")


class Sender(Protocol):
	"""Hands one change to one kind of store."""

	def send(self, change: dict) -> SendResult:
		"""Send the change and report what came of it."""


def registered_senders():
	"""System code to dotted path, as this bench's apps declare them. The last one wins."""
	registered = frappe.get_hooks(HOOK) or {}
	return {code: paths[-1] for code, paths in registered.items() if paths}


def sender_class(system_code):
	"""The sender's class for one kind of store, or None when none is installed."""
	path = registered_senders().get(system_code)
	return frappe.get_attr(path) if path else None


def get_sender(system_code):
	"""The sender for one kind of store, or None when none is installed."""
	found = sender_class(system_code)
	return found() if found else None


def sender_held_reason(system_code, external_instance):
	"""What the store's own sender says holds this store, or None.

	A sender may say why nothing can go to a store now, in words for the Held Because box, with
	a static method ``store_held_reason(external_instance)``: no connection to the store, or
	sending not switched on there. It reads only.
	"""
	found = sender_class(system_code)
	check = getattr(found, "store_held_reason", None) if found else None
	return check(external_instance) if check else None
