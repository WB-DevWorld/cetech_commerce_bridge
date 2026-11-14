# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

"""What a sender is, and how the worker finds the one for a store.

A sender takes one change and says what came of it. It belongs to one kind of store and lives
in that store's folder. It registers in this app's ``hooks.py``:

    commerce_bridge_senders = {"woocommerce": "cetech_commerce_bridge.woocommerce.sender.Sender"}

The key is the System Code of the store's PIM External System. No sender is registered in this
version, on purpose: nothing is sent to any store until the owner names a staging store
(decision D13 in cetech_pim/CLAUDE.md).

Rules for whoever writes a sender:

- Say ``Sent`` only when the store has confirmed the change.
- Say ``Failed`` when it certainly did not go through and trying again can help (the store was
  busy, the line dropped before anything was sent).
- Say ``Refused`` when the store said no and trying again would give the same answer.
- Say ``Not Confirmed`` whenever the change may have arrived but no answer came back. The send
  list then stops and asks a person, and never sends the same change twice by guessing.
- Write nothing to the database. The worker records the result.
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


def get_sender(system_code):
	"""The sender for one kind of store, or None when none is installed."""
	path = registered_senders().get(system_code)
	if not path:
		return None
	return frappe.get_attr(path)()
