# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

"""What a round says of itself on the Store Connection never costs the round its work (27 Dec 2026).

Products, prices, stock, orders, stops: each writes on the same Store Connection what it found and when.
When two of them write there at the same moment, MariaDB refuses the second with "Record has changed since
last read", and everything that one had put on the send list was undone with it. Found on staging when
35 products were marked "not sold on" one shop at once: that started 35 jobs together, and ten were lost.
The round of every hour finds such work again; until then a shop goes on selling what somebody stopped.

So the work is kept first. The words are written after it, on their own, and again when they clash. Words
that still cannot be written are left out: the next round writes its own.
"""

import frappe

CONNECTION = "Bridge Store Connection"
# Somebody else was at the same record at the same moment. It passes by itself.
CLASHES = (frappe.QueryDeadlockError, frappe.QueryTimeoutError)
TRIES = 3


def write(store, values, commit=True):
	"""Write ``values`` on the store's connection, for a round whose work is done. With ``commit`` the work
	is kept first; without it everything stays one transaction, and the caller hears of a clash."""
	if commit:
		frappe.db.commit()
	for _try in range(TRIES):
		try:
			frappe.db.set_value(CONNECTION, store, values, update_modified=False)
			if commit:
				frappe.db.commit()
			return True
		except CLASHES:
			if not commit:
				raise
			frappe.db.rollback()
	return False


def afresh_after_a_clash(work, *args, **kwargs):
	"""What ``work`` returns, done afresh when it clashes with another job, such as the sender at a change
	that ``work`` replaces. Only for work that commits by itself: what it had not kept is undone first."""
	for left in reversed(range(TRIES)):
		try:
			return work(*args, **kwargs)
		except CLASHES:
			if not left or not kwargs.get("commit", True):
				raise
			frappe.db.rollback()
