# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

"""A product feed made before the tick Products With No Condition Are New keeps saying what it said."""

import frappe


def execute():
	feed = frappe.qb.DocType("Bridge Product Feed")
	frappe.qb.update(feed).set(feed.no_condition_is_new, 1).run()
