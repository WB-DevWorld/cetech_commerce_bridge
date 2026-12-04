# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

"""Words on screen (rule 12): numbers that agree with them (1 order, 2 orders), and people by name."""

import frappe


def in_words(number, one, many):
	"""``one`` for exactly one, else ``many`` with the number in place of {0}.

	Both are passed already translated, so that each stays a whole sentence part to translate:
	``in_words(count, _("1 order read"), _("{0} orders read"))``.
	"""
	return one if number == 1 else many.format(number)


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
