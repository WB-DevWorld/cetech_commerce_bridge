# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

"""The shop's tills: who sells there, whose cash the change comes from, and which till is a cashier's own.

**Cashiers sell at the till only** (Frank, 18 Dec 2026). The till runs in Sales Invoice mode, so a till sale and a desk sale are the same record type and
role permissions cannot tell them apart. This check refuses a desk invoice (``is_pos`` off) for a
person whose only selling role is the cashier role. Till sales and till returns are untouched, and
so is anyone who also holds an accounts, sales or system role. It writes nothing.

**The change comes out of the till's own cash** (found by selling on the till's real screen, 27 Dec
2026). ERPNext's screen takes the cash account of the login's default company first and the till's
company afterwards, so a till of another company sells with that company's account in Account for
Change Amount, unless the POS Profile names one. ERPNext then never takes the change out of the cash
account: 25 paid with a note of 30 stands in the books as 30 in cash, while the drawer holds 25.

**A cashier's own till** is the one POS Profile that names them, for ``public/js/store_till.js``.
"""

import frappe
from frappe import _
from frappe.utils import cint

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


def change_from_own_cash(doc, method=None):
	"""Sales Invoice ``validate``: the change of a till sale is given from the cash the sale goes to.

	Replaced is an account of another company, and one that no payment of this sale goes to: where
	ERPNext books no lines of its own for change (POS Settings, the usual way), it takes the change
	only out of a payment on that very account, and otherwise leaves it in cash. ERPNext refuses an
	account of another company on a POS Invoice by itself.
	"""
	account = doc.get("account_for_change_amount")
	if not cint(doc.get("is_pos")) or not account:
		return
	accounts = [row.account for row in doc.get("payments") or () if row.get("account")]
	cash = next(
		(
			row.account
			for row in doc.get("payments") or ()
			if row.get("type") == "Cash" and row.get("account")
		),
		None,
	)
	if frappe.get_cached_value("Account", account, "company") != doc.company:
		doc.account_for_change_amount = cash or frappe.get_cached_value(
			"Company", doc.company, "default_cash_account"
		)
	elif (
		cash
		and account not in accounts
		and not cint(frappe.db.get_single_value("POS Settings", "post_change_gl_entries"))
	):
		doc.account_for_change_amount = cash


@frappe.whitelist()
def my_tills():
	"""The tills in use that name this person: ``[{"name", "company"}]``. Nothing else about them."""
	if not frappe.has_permission("POS Profile", "read"):
		return []
	return frappe.get_list(
		"POS Profile",
		filters=[["POS Profile User", "user", "=", frappe.session.user], ["disabled", "=", 0]],
		fields=["name", "company"],
		order_by="name",
		distinct=True,
	)
