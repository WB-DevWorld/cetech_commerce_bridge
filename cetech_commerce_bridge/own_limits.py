# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

"""What the person who looks may see, asked of the database before anything is counted or chosen.

ERPNext limits a login to some companies, warehouses or customers (User Permission). Only
``frappe.get_list`` keeps to that by itself: ``frappe.get_all``, ``frappe.db.count`` and SQL see every
company's records. A number counted that way is not the number of rows somebody can open, and a list that
takes the oldest five hundred first and asks for the person's rights afterwards can lose their own work
behind another company's.

So a number on the first page comes from ``how_many``, and SQL with a limit takes ``only``.
"""

import frappe
from frappe.core.doctype.user_permission.user_permission import get_user_permissions
from frappe.desk.reportview import build_match_conditions


def how_many(doctype, filters=None):
	"""How many of these records this person may open."""
	return frappe.get_list(doctype, filters=filters, fields=[{"COUNT": "*", "as": "found"}], limit=0)[0].found


def only(doctype, alias):
	"""``" and (…)"`` for SQL in which ``alias`` stands for this doctype's table: the records this person may
	open. Empty for somebody without limits. The SQL has to be given values (``{}`` will do), because a
	percent sign in a name is written twice here."""
	if not frappe.has_permission(doctype, "read"):
		return " and 1 = 0"
	found = build_match_conditions(doctype)
	return f" and ({found.replace(f'`tab{doctype}`.', f'`{alias}`.')})" if found else ""


def companies():
	"""The companies that ERPNext keeps this login to. Empty for a login without such a limit."""
	return [row.get("doc") for row in get_user_permissions(frappe.session.user).get("Company") or []]
