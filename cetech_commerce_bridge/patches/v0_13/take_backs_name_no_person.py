# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

"""A change the store app took back itself names no person as having decided it.

Up to 0.13.0 a take-back put the login whose action led to it (or Administrator, for the hourly
working-out) in Decided By, and the page said "A PIM Manager cancelled this change". The re-run of
the test sheets of 4 Dec 2026 found that untrue: no one decided it. A take-back is known by its
Note, which starts "Taken back". Only cancelled changes; running it again changes nothing.
Display only: `modified` is not changed.
"""

import frappe

CHANGE = "Bridge Outgoing Change"


def execute():
	frappe.db.sql(
		f"""update `tab{CHANGE}` set decided_by = null
		where status = 'Cancelled' and decision_note like 'Taken back%%' and ifnull(decided_by, '') != ''"""
	)
