# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

"""Cashiers sell at the till only (Frank, 18 Dec 2026).

The till runs in Sales Invoice mode, so a till sale and a desk sale are the same record type and
role permissions cannot tell them apart. This check refuses a desk invoice (``is_pos`` off) for a
person whose only selling role is the cashier role. Till sales and till returns are untouched, and
so is anyone who also holds an accounts, sales or system role. It writes nothing.
"""

import frappe
from frappe import _

CASHIER_ROLE = "CETECH POS Cashier"

# Holding any of these, a person may also make desk invoices.
DESK_ROLES = frozenset(
	{
		"System Manager",
		"Accounts Manager",
		"Accounts User",
		"Sales Manager",
		"Sales User",
		"Sales Master Manager",
	}
)


def is_cashier_only(user: str | None = None) -> bool:
	"""True when the person holds the cashier role and no role that makes desk invoices."""
	user = user or frappe.session.user
	if user == "Administrator":
		return False
	roles = set(frappe.get_roles(user))
	return CASHIER_ROLE in roles and not (roles & DESK_ROLES)


def refuse_desk_invoice_for_cashier(doc, method=None):
	"""Sales Invoice ``validate``: a cashier may save or submit a till invoice only."""
	if frappe.flags.in_install or frappe.flags.in_migrate or frappe.flags.in_patch:
		return
	if doc.get("is_pos"):
		return
	if not is_cashier_only():
		return
	frappe.throw(
		_(
			"Cashiers make sales at the till only. Open the till to sell, or ask an accounts "
			"or sales colleague to make this desk invoice."
		),
		title=_("Use the till"),
	)
