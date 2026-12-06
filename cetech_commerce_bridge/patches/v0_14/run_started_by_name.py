# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

"""Give the Take-In Runs and Import Runs made before the name of the person who started them.

Their pages showed the login in Started By, where staff read names, as the PIM's write-up runs did
until cetech_pim 0.20.4 (its readiness note of 5 Dec 2026, item 10). New runs keep the name when
they are made (`wording.person_name`); this fills it for the runs made before, from the login they
keep.

One update for each person who started runs of a kind, so a site with many runs takes about as
long as one with few, and a site with no runs changes nothing. A name already there is left.
`modified` is not touched, and running it again changes nothing.
"""

import frappe

from cetech_commerce_bridge.wording import person_name

RUNS = ("Bridge Take-In Run", "Bridge Import Run")


def execute():
	for doctype in RUNS:
		if not frappe.db.table_exists(doctype) or not frappe.db.has_column(doctype, "started_by_name"):
			continue
		logins = frappe.db.sql_list(
			f"""select distinct started_by from `tab{doctype}`
			where ifnull(started_by, '') != '' and ifnull(started_by_name, '') = ''"""
		)
		for login in logins:
			frappe.db.sql(
				f"""update `tab{doctype}` set started_by_name = %s
				where started_by = %s and ifnull(started_by_name, '') = ''""",
				(person_name(login), login),
			)
