# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

"""Words on screen (rule 12): numbers that agree with them (1 order, 2 orders), and people by name."""

import frappe
from frappe import _


def in_words(number, one, many):
	"""``one`` for exactly one, else ``many`` with the number in place of {0}.

	Both are passed already translated, so that each stays a whole sentence part to translate:
	``in_words(count, _("1 order read"), _("{0} orders read"))``.
	"""
	return one if number == 1 else many.format(number)


def withdrawn_after_its_sales_order(status, sales_order):
	"""What a store order says for a person when the shop cancelled or refunded the order after its
	Sales Order was made.

	Where a person has cancelled that Sales Order already, they are not sent to cancel it a second
	time: an order that nobody collected is cancelled here first and at the shop afterwards, as the
	store order itself says (collection.py), and the next reading then finds it cancelled there."""
	if frappe.db.get_value("Sales Order", sales_order, "docstatus") == 2:
		return _(
			"The store says this order is now {0}. Its Sales Order {1} is already cancelled, so nothing is left to cancel here. If a Payment Entry was made for this order, delete its draft or book the refund. Then press Dealt With by Hand."
		).format(status, sales_order)
	return _(
		"The store says this order is now {0}, after its Sales Order {1} was made. Cancel or change the Sales Order."
	).format(status, sales_order)


def refunded_after_its_sales_order(amount, sales_order):
	"""What a store order says for a person when the shop gave part of the money back after its Sales
	Order was made. ``amount``: all that went back so far, with its currency."""
	return _(
		"The store refunded {0} of this order after its Sales Order {1} was made. Change the Sales Order to what is still to be sent, or make a credit note if it is invoiced, then press The payment is right."
	).format(amount, sales_order)


def changed_after_its_sales_order(sales_order, was, now):
	"""What a store order says for a person when the shop's staff changed the order after its Sales Order was
	made. ``was`` and ``now``: its total before and after, with the currency."""
	total, lines = _changed_words()
	return total.format(sales_order, was, now) if was != now else lines.format(sales_order, now)


def says_it_was_changed(problem):
	"""Whether a store order waits with one of those sentences, in the language it was written in."""
	return any(str(problem or "").startswith(words.split("{0}")[0]) for words in _changed_words())


def _changed_words():
	return (
		_(
			"The store changed this order after its Sales Order {0} was made: its total was {1} and is now {2}. Compare the lines, change the Sales Order, then press The payment is right."
		),
		_(
			"The store changed the lines of this order after its Sales Order {0} was made; its total is still {1}. Compare the lines, change the Sales Order, then press The payment is right."
		),
	)


def full_names(doc, fieldnames):
	"""{field: the person's full name} for the logins a record names, for its page to show.

	Frappe shows a link to a login by its full name when the record carries ``<field>_full_name``
	(``frappe.form.link_formatters["User"]``); without it, the login's email shows (the re-run of
	4 Dec 2026: Decided By and Dealt With By showed sheets.sales@sheets.test). Nothing is stored.
	"""
	names = {}
	for fieldname in fieldnames:
		user = doc.get(fieldname)
		name = user and frappe.db.get_value("User", user, "full_name")
		if name:
			names[fieldname] = name
	return names


# The length of a Data field, which a record's kept name is.
NAME_LENGTH = 140


def person_name(login):
	"""The name of the person behind a login, to keep on a record whose list shows it.

	First and last name, as Frappe gives them (`frappe.utils.get_fullname`); the login itself when
	the user has no name or is gone. Kept, unlike `full_names`, because a list and its filter read
	only what the record holds (the runs, from cetech_pim 0.20.4's write-up runs).
	"""
	from frappe.utils import get_fullname

	return str(get_fullname(login) or login)[:NAME_LENGTH]


def order_and_shop(other, shop):
	"""Another store order in a sentence for a person who looks at an order of ``shop``: its number, and
	the shop's name too where that is another one, because two shops may take money into one wallet or one
	Paystack account and use the same numbers. ``other``: its order_number, external_instance, store_name."""
	if other.external_instance == shop:
		return other.order_number
	return _("{0} of the shop {1}").format(other.order_number, other.store_name or other.external_instance)
