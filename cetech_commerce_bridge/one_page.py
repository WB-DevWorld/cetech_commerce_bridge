# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

"""A page asks the same small question once, however many rows it has.

A list of thirty orders asked thirty times which kind of shop they come from, whether its delivery set-up
counts and which of its choices are pick-ups: more than a thousand questions to the database for one first
page (counted on 27 Dec 2026). Such a question is marked ``once_a_page``, and what puts a page together does
it inside ``one_page()``.

Only while a page is read. Outside of it every question is asked afresh, so a press that changes something
never works with an answer from before its own change. Frappe's ``request_cache`` would keep the answer for the
whole request, also across what the request writes.
"""

from contextlib import contextmanager
from copy import copy
from functools import wraps

import frappe

KEPT = "cetech_one_page"


@contextmanager
def one_page():
	"""While a page is put together. One page inside another is the same page."""
	if getattr(frappe.local, KEPT, None) is not None:
		yield
		return
	setattr(frappe.local, KEPT, {})
	try:
		yield
	finally:
		setattr(frappe.local, KEPT, None)


def once_a_page(ask):
	"""For a function that only reads, whose answer depends on what it is given and who asks. What it is
	given has to be hashable: a name, a number, a tuple. Whoever asks gets a copy to change as they like."""

	@wraps(ask)
	def asked(*args, **kwargs):
		kept = getattr(frappe.local, KEPT, None)
		if kept is None:
			return ask(*args, **kwargs)
		key = (ask.__module__, ask.__qualname__, frappe.session.user, args, tuple(sorted(kwargs.items())))
		if key not in kept:
			kept[key] = ask(*args, **kwargs)
		return copy(kept[key])

	return asked
