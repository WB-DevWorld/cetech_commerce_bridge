# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

"""The incoming list: every message from a store, kept until it has been dealt with.

A message is news from a store: an order was placed, a payment came in, a product changed. It
arrives in one of two ways, and both put it on the same list:

- the store sends it to this app's door (``door.receive``), and the *receiver* for that kind of
  store checks it is genuine;
- this app fetches it from the store, on a timer (later; the staging shop sends no messages).

The list keeps a message before anything acts on it, drops a repeat, and hands each message to
the *handler* for its kind, one at a time and in order. A handler failure is tried again, then
stops for a person.

Since 0.14.1 (the API rules of 14 Dec 2026) a receiver exists for WooCommerce stores
(``woocommerce/receiver.py``: it checks the webhook's signature with the secret typed on the
store's connection, and turns every message away while none is typed), and one handler, for
orders (``woocommerce/order_messages.py``). Since 18 Dec 2026 a second receiver takes a Medusa
store's signed order events (``medusa/receiver.py``, contract in docs/MEDUSA_WEBHOOKS.md), kept
under ``medusa.order.*`` for their own handler (``medusa/order_messages.py``).
``tests/test_bridge_app.py`` fails if another appears.

- ``inbox``: put a message on the list, and what a PIM Manager may do with one.
- ``worker``: hand each message that is due to its handler.
- ``handlers``, ``receivers``: what those are, and how they are found.
- ``door``: the web address a store sends to.
"""

from cetech_commerce_bridge.sending import MANAGER_ROLES, RETRY_WAIT_MINUTES, STUCK_AFTER_MINUTES

MESSAGE = "Bridge Incoming Message"
HANDLING = "Bridge Handling Attempt"

RECEIVED = "Received"
IN_HAND = "Being Handled"
HANDLED = "Handled"
WILL_RETRY = "Will Retry"
NEEDS_ATTENTION = "Needs Attention"
SET_ASIDE = "Set Aside"

# A message the worker may pick up.
DUE_STATUSES = (RECEIVED, WILL_RETRY)
# A message that still stands in the way of a later message about the same thing.
UNFINISHED_STATUSES = (RECEIVED, WILL_RETRY, NEEDS_ATTENTION, IN_HAND)

HELD_NO_HANDLER = "Nothing Handles This Kind Yet"
HELD_EARLIER_MESSAGE = "An Earlier Message Is Not Finished"
HELD_STORE_OFF = "Store Switched Off"

OUTCOME_HANDLED = "Handled"
OUTCOME_FAILED = "Failed"
OUTCOME_REFUSED = "Refused"
OUTCOMES = (OUTCOME_HANDLED, OUTCOME_FAILED, OUTCOME_REFUSED)

HOW_PUSHED = "Sent by the Store"
HOW_FETCHED = "Fetched from the Store"

DEFAULT_MAX_ATTEMPTS = 5
# The largest message kept, as text. A store's order is a few kilobytes.
MAX_PAYLOAD_BYTES = 1024 * 1024

__all__ = [
	"MANAGER_ROLES",
	"RETRY_WAIT_MINUTES",
	"STUCK_AFTER_MINUTES",
]
