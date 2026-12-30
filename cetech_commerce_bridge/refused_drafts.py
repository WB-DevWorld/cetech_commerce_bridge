# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

"""A draft Sales Order that ERPNext refuses never stops the orders after it (24 Dec 2026).

ERPNext, or another app on the site, may refuse a Sales Order for reasons the store app does not
know beforehand: a disabled item, a price below its floor, a closed year. Everything written for that
one order (a new customer, an address, the Sales Order itself) is then undone, the Store Order is set
to Needs a Person with the reason, and the caller goes on with the next. A person corrects what was
named and presses Make its draft Sales Order. The whole error is in the Error Log.

The same holds one step earlier (28 Dec 2026): an order that ERPNext refuses to keep when it is read. Its
number, its state and the reason are kept as a Store Order that waits for a person, and the orders after it
are read. Until then the reading ended there, every five minutes again, and nobody was told. Such an order has
no currency yet, which is how the next reading knows it: once it can be kept whole, it waits for its draft
like any other.

A deadlock, a wait for a lock and a worker out of time are no refusal: they are raised as before, the
order stays Waiting, and the next round tries it again.
"""

import frappe
from frappe import _
from frappe.utils import now_datetime
from rq.timeouts import BaseTimeoutException

from cetech_commerce_bridge.wording import in_words

ORDER = "Bridge Store Order"
NEEDS_A_PERSON = "Needs a Person"
ASIDE = "aside"
SAVEPOINT = "bridge_draft_order"
KEEPING = "bridge_keep_order"
PASSING = (frappe.QueryDeadlockError, frappe.QueryTimeoutError, BaseTimeoutException)


def make_or_hand_over(make, hand_over):
	"""What ``make()`` returns, or, when it is refused, what ``hand_over(reason)`` does."""
	messages = len(frappe.local.message_log)
	frappe.db.savepoint(SAVEPOINT)
	try:
		return make()
	except PASSING:
		raise
	except Exception as error:
		whole = frappe.get_traceback()
		frappe.db.rollback(save_point=SAVEPOINT)
		# The reason goes on the order. Left here, it would also stand as a message of the whole round.
		del frappe.local.message_log[messages:]
		frappe.log_error(title=_("Store app: draft Sales Order not made"), message=whole)
		return hand_over(
			_(
				"ERPNext refused the draft Sales Order: {0} Nothing of it was kept. Correct what it names, then press Make its draft Sales Order. Or make the Sales Order by hand, then press Dealt With by Hand."
			).format(_sentence(error))
		)


def keep_or_set_aside(keep, store, name, store_order_id, shown, status):
	"""What ``keep()`` returns, or "aside" when ERPNext refuses to keep the order: then a person sees that it
	is there, with the reason. ``name``: of its Store Order. ``shown``: the number that people read."""
	messages = len(frappe.local.message_log)
	frappe.db.savepoint(KEEPING)
	try:
		return keep()
	except PASSING:
		raise
	except Exception as error:
		whole = frappe.get_traceback()
		frappe.db.rollback(save_point=KEEPING)
		del frappe.local.message_log[messages:]
		frappe.log_error(title=_("Store app: order not kept"), message=whole)
		reason = _(
			"ERPNext could not take over this order as the shop has it: {0} Open the order in the shop and correct what it names there: the next reading takes it up."
		).format(_sentence(error))
	if frappe.db.exists(ORDER, name):
		# Kept before, and what the shop says now is refused: what was kept stays.
		frappe.db.set_value(ORDER, name, {"intake_state": NEEDS_A_PERSON, "problem": reason})
		return ASIDE
	doc = frappe.get_doc(
		{
			"doctype": ORDER,
			"title": _("Order {0}").format(shown)[:140],
			"external_instance": store,
			"store_order_id": str(store_order_id),
			"order_number": str(shown),
			"store_status": status,
			"first_seen_on": now_datetime(),
			"last_read_on": now_datetime(),
			"intake_state": NEEDS_A_PERSON,
			"problem": reason,
		}
	)
	doc.flags.from_orders = True
	doc.insert(ignore_permissions=True, set_name=name)
	return ASIDE


def was_set_aside(order):
	"""Whether a Store Order only says that ERPNext could not keep it. A shop's order always has a currency."""
	return order.intake_state == NEEDS_A_PERSON and not order.sales_order and not order.currency


def not_kept_words(count):
	"""For the note of a round, on the Store Connection."""
	return _("{0} (Store Orders, State Needs a Person).").format(
		in_words(
			count,
			_("ERPNext could not take over 1 of them as the shop has it"),
			_("ERPNext could not take over {0} of them as the shop has them"),
		)
	)


def _sentence(error):
	text = (
		" ".join(frappe.utils.strip_html(str(error).replace("<br>", " ")).split())[:500]
		or error.__class__.__name__
	)
	return text if text.endswith((".", "!", "?")) else text + "."
