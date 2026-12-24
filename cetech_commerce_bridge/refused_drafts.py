# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

"""A draft Sales Order that ERPNext refuses never stops the orders after it (24 Dec 2026).

ERPNext, or another app on the site, may refuse a Sales Order for reasons the store app does not
know beforehand: a disabled item, a price below its floor, a closed year. Everything written for that
one order (a new customer, an address, the Sales Order itself) is then undone, the Store Order is set
to Needs a Person with the reason, and the caller goes on with the next. A person corrects what was
named and presses Make its draft Sales Order. The whole error is in the Error Log.

A deadlock, a wait for a lock and a worker out of time are no refusal: they are raised as before, the
order stays Waiting, and the next round tries it again.
"""

import frappe
from frappe import _
from rq.timeouts import BaseTimeoutException

SAVEPOINT = "bridge_draft_order"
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


def _sentence(error):
	text = (
		" ".join(frappe.utils.strip_html(str(error).replace("<br>", " ")).split())[:500]
		or error.__class__.__name__
	)
	return text if text.endswith((".", "!", "?")) else text + "."
