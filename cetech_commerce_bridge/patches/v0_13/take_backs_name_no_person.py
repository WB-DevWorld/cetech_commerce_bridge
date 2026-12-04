# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

"""A change the store app took back itself names no person as having decided it.

Up to 0.13.0 a take-back put the login whose action led to it (or Administrator, for the hourly
working-out) in Decided By, and the page said "A PIM Manager cancelled this change". The re-run of
the test sheets of 4 Dec 2026 found that untrue: no one decided it. A take-back is known only by its
Note, so the Note has to be one of the store app's own take-back sentences, word for word (the
sentences below, every one the store app wrote from 0.12.0 to 0.13.1, with what it filled in where
they hold {0}). A Note a PIM Manager or System Manager typed keeps its person, even one that starts
with the same words: the upgrade rehearsal of 4 Dec 2026 met "Taken back by hand: the customer
collected order 8102 ...", and the review of 0.13.1 "taken back, not wanted now". The page then says
who cancelled it, as it does for every change with a Decided By.

Only cancelled changes; running it again changes nothing. Display only: `modified` is not changed.
"""

import re

import frappe

CHANGE = "Bridge Outgoing Change"
# The store app keeps at most this much of a take-back's Note (`[:500]` where it writes it).
NOTE_LENGTH = 500

# Every Note the store app wrote when it took a change back, 0.12.0 to 0.13.1 (`woocommerce/
# prices.py`, `b2bking.py`, `order_progress.py`), as the code holds it. Kept here word for word:
# these are the Notes already on a site, whatever later versions write.
TAKE_BACK_SENTENCES = (
	"Taken back, as nothing is worked out for this store now. {0}",
	"Taken back: Send Group Prices to This Store was unticked on the Store Connection before this price went to the store.",
	"Taken back: Send Prices to This Store was unticked on the Store Connection before this change went to the store.",
	"Taken back: no Price List for Sale Prices is chosen any more, so this sale price is not sent. The store keeps its own sale prices.",
	"Taken back: no price list is chosen for the store's prices any more, so this change is not sent. Once a System Manager chooses one on the Store Connection, the prices are worked out again.",
	"Taken back: no sale price the store app sent for this product is left to end, so this change is not sent. A sale price someone set at the store is left as it is.",
	"Taken back: the Delivery Note {0} was cancelled before this change went to the store.",
	"Taken back: the Price List for Sale Prices, {0}, is no longer in {1}, the currency of the store's prices, so this sale price is not sent. A System Manager chooses a sale list in {1} on the Store Connection, or empties it.",
	"Taken back: the price list {0} is in {1}, but the store sells in {2}, so this change is not sent. Once a System Manager chooses a price list in {2} on the Store Connection, the prices are worked out again.",
	"Taken back: the sale price of {0} in {1} is not lower than its normal price in {2} any more, so this sale price is not sent.",
	"Taken back: when group prices were worked out again, there was no group price to send for this product and B2BKing group (the group has no price list in the store's currency, is no longer at the store, or the store no longer has the product), so this price is not sent.",
	"Taken back: when the prices were worked out again, there was no price to send for this product: the store no longer has it, its choices carry the prices now, or it has no ERPNext Item. So this price is not sent. If the store should still have it, check the store number the PIM keeps for it.",
	"Taken back: when the prices were worked out again, there was no sale price to send for this product: the store no longer has it, its choices carry the prices now, or it has no ERPNext Item. So this sale price is not sent.",
	"Taken back: {0} has no price above nought in {1} any more, and a sale price goes only with one, so this sale price is not sent.",
	"Taken back: {0} has no price above nought in {1} any more, so this price is not sent. If it should have one, enter it there: it goes on the send list within the hour.",
	"Taken back: {0} has no price above nought in {1} for B2BKing group {2} any more, so this price is not sent.",
	"Taken back: {0} has no sale price above nought in {1} that runs today or starts later, so this sale price is not sent.",
)
PLACE = re.compile(r"\{\d\}")


def execute():
	found = frappe.db.sql(
		f"""select name, decision_note from `tab{CHANGE}`
		where status = 'Cancelled' and decision_note like 'Taken back%%' and ifnull(decided_by, '') != ''""",
		as_dict=True,
	)
	names = [row.name for row in found if is_take_back_note(row.decision_note)]
	if names:
		frappe.db.sql(f"update `tab{CHANGE}` set decided_by = null where name in %(names)s", {"names": names})


def is_take_back_note(note):
	"""Whether a Note is one of the store app's own take-back sentences, word for word."""
	note = str(note or "")
	return any(pattern.fullmatch(note) for pattern in _patterns(cut=len(note) >= NOTE_LENGTH))


def _patterns(cut=False):
	"""Each sentence as a pattern: its words exactly, anything (or nothing) where it holds {0}, {1} or {2}.

	For a Note cut at NOTE_LENGTH, also each sentence's beginning: up to at least its second run of
	fixed words, after which the Note may stop anywhere (its first words alone, "Taken back: ",
	could be anyone's).
	"""
	for sentence in TAKE_BACK_SENTENCES:
		parts = [re.escape(part) for part in PLACE.split(sentence)]
		yield re.compile("(?s)" + "(.*)".join(parts))
		if cut:
			for end in range(2, len(parts)):
				yield re.compile("(?s)" + "(.*)".join(parts[:end]) + "(.*)")
