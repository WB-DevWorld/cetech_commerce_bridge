# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

"""The send list: every change meant for a store, kept until the store has confirmed it.

Nothing in this package reaches a store. It keeps the list, decides what may go next, counts
attempts and waits between them, and stops for a person when it cannot go on. The code that
talks to one kind of store is a *sender*; it lives in that store's folder and registers itself
through the hook ``commerce_bridge_senders``.

- ``outbox``: put a change on the list, and the three things a PIM Manager may do with one.
- ``worker``: take the changes that are due and hand each to its sender, one at a time, each store
  in its turn; stops and stock figures before the rest.
- ``senders``: what a sender is, and how the worker finds one.
- ``sync_log_line``: the PIM's Sync Log line for a product or a choice the store confirmed.
"""

CHANGE = "Bridge Outgoing Change"
ATTEMPT = "Bridge Send Attempt"

WAITING = "Waiting"
SENDING = "Sending"
SENT = "Sent"
WILL_RETRY = "Will Retry"
NEEDS_ATTENTION = "Needs Attention"
NOT_CONFIRMED = "Not Confirmed"
REPLACED = "Replaced"
CANCELLED = "Cancelled"

# A change the worker may pick up.
DUE_STATUSES = (WAITING, WILL_RETRY)
# A change that has not gone out and that a newer change to the same thing may replace.
REPLACEABLE_STATUSES = (WAITING, WILL_RETRY, NEEDS_ATTENTION)
# A change that still stands in the way of a later change to the same thing.
UNFINISHED_STATUSES = (WAITING, WILL_RETRY, NEEDS_ATTENTION, SENDING, NOT_CONFIRMED)
# A change that was withdrawn and counts for nothing.
WITHDRAWN_STATUSES = (REPLACED, CANCELLED)

HELD_NO_SENDER = "No Sender Installed"
HELD_STORE_OFF = "Store Switched Off"
HELD_STORE_NOT_LIVE = "Store Not Live"
HELD_EARLIER_CHANGE = "An Earlier Change Is Not Finished"
HELD_WAITS_FOR = "Its Main Record Is Not at the Store Yet"
# Said by a store's sender (its store_held_reason), in these words.
HELD_NO_CONNECTION = "No Connection to This Store"
HELD_SENDING_NOT_ALLOWED = "Sending Not Allowed for This Store"

# A product the store does not have yet, at a store that holds new products until its delivery is set
# up (delivery_setup.py). Stock figures, prices, stops and products the store has are never held by these.
HELD_NO_DELIVERY_SETUP = "No Delivery Set-up for This Shop Yet"
HELD_NO_PICK_UP = "No Pick-up Choice at This Shop Yet"

# Reasons about one change. Every other reason is about its whole store, and is gone for all its
# changes at once when the store opens.
HELD_BY_ANOTHER_CHANGE = (HELD_EARLIER_CHANGE, HELD_WAITS_FOR)
HELD_FOR_DELIVERY = (HELD_NO_DELIVERY_SETUP, HELD_NO_PICK_UP)
HELD_ABOUT_ONE_CHANGE = (*HELD_BY_ANOTHER_CHANGE, *HELD_FOR_DELIVERY)

# Whose turn comes first at one store (the box Turn on a change). A lower number goes first.
TURN_STOP = 0  # take a product off sale
TURN_SOLD_OUT = 1  # a stock figure of nought
TURN_STOCK = 2  # any other stock figure
# Everything else, in the order it was listed. Never split this one: a product's content and a price
# can carry the same fact, so the one listed later has to arrive later.
TURN_REST = 3

# The kinds of change that go before others. Named here as every kind of store names them.
STOCK_OPERATION = "stock.level.save"
STOP_OPERATION = "catalogue.product.stop"

OUTCOME_SENT = "Sent"
OUTCOME_FAILED = "Failed"
OUTCOME_REFUSED = "Refused"
OUTCOME_NOT_CONFIRMED = "Not Confirmed"
OUTCOMES = (OUTCOME_SENT, OUTCOME_FAILED, OUTCOME_REFUSED, OUTCOME_NOT_CONFIRMED)

DEFAULT_MAX_ATTEMPTS = 5
# Minutes to wait after the first, second, third... failed attempt. The last value repeats.
RETRY_WAIT_MINUTES = (1, 5, 15, 60, 240)
# A change that has been "Sending" this long lost its worker. Nobody knows whether it arrived.
STUCK_AFTER_MINUTES = 15

MANAGER_ROLES = frozenset({"PIM Manager", "System Manager"})
