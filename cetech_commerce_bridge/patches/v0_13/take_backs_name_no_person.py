# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

"""A change the store app took back itself names no person as having decided it.

Up to 0.13.0 a take-back put the login whose action led to it (or Administrator, for the hourly
working-out) in Decided By, and the page said "A PIM Manager cancelled this change". The re-run of
the test sheets of 4 Dec 2026 found that untrue: no one decided it. A take-back is known by its
Note, which starts as the store app's own notes do, capitals included ("Taken back: ...", or "Taken
back, as nothing is worked out for this store now. ..."; every take-back note from 0.12.0 on). A
person's own note that only looks like one ("taken back, not wanted now") keeps its person: the
database's LIKE ignores capitals, so the notes are compared here (the review of 0.13.1). Only
cancelled changes; running it again changes nothing. Display only: `modified` is not changed.
"""

import frappe

CHANGE = "Bridge Outgoing Change"
# How each of the store app's own take-back notes starts.
TAKE_BACK_NOTES = ("Taken back:", "Taken back, as nothing is worked out for this store now.")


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
	"""Whether a Note is one of the store app's own take-back notes, capitals included."""
	return str(note or "").startswith(TAKE_BACK_NOTES)
