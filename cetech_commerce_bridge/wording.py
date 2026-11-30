# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

"""Numbers that agree with their words on screen (rule 12): 1 order, 2 orders."""


def in_words(number, one, many):
	"""``one`` for exactly one, else ``many`` with the number in place of {0}.

	Both are passed already translated, so that each stays a whole sentence part to translate:
	``in_words(count, _("1 order read"), _("{0} orders read"))``.
	"""
	return one if number == 1 else many.format(number)
