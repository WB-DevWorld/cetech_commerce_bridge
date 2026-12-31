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

**The price and the tax of a till sale go together** (same day, a trade customer on the screen).
ERPNext's screen keeps the till's own price list, whose prices hold the tax, for a customer whose
Customer Group has a list of its own, and still takes the tax that is added on top for that group: 12.00
on the shelf became 14.40. At Checkout the server then took the group's list without its prices. The
answer the screen gets now names the list the server will use, with the tax that belongs to it.

**A customer who has an address** (31 Dec 2026, a cashier on staging). A cashier may not read addresses, and
ERPNext answered nothing at all about such a customer: "Not permitted", and out of the till. Where the screen
was got past, it refused to save the sale for the same reason. The answer now comes without the words of the
address, and the sale gets them when it is saved (``TillSale``). No right is given to anybody: a cashier still
opens no address, and only the sale in hand holds the words of its own customer's.

**A cashier's own till** is the one POS Profile that names them, for ``public/js/store_till.js``.
"""

import frappe
from erpnext.accounts.party import (
	_get_party_details,
	get_default_price_list,
	get_party_details,
	validate_party_company,
)
from frappe import _
from frappe.utils import cint

CASHIER_ROLE = "CETECH POS Cashier"
# What ERPNext answers about a customer in the words of their addresses.
ADDRESS_WORDS = ("address_display", "shipping_address", "dispatch_address_display")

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


def _adds_on_top(template):
	"""Whether a sales tax template puts tax on top of the prices, rather than reading it out of them."""
	return bool(
		template
		and frappe.db.exists(
			"Sales Taxes and Charges",
			{
				"parent": template,
				"parenttype": "Sales Taxes and Charges Template",
				"included_in_print_rate": 0,
				"rate": ["!=", 0],
			},
		)
	)


@frappe.whitelist()
def party_details(**asked):
	"""ERPNext's ``get_party_details`` (hook ``override_whitelisted_methods``), put right for a till.

	Asked without a till, or about a supplier, the answer is ERPNext's own, untouched. For a customer at
	a till:

	- **The price list** is the one ERPNext's server will put on the sale: the customer's own, else their
	  Customer Group's, else the till's.
	- **The tax** of a sale at the till's own prices is the till's own, unless what ERPNext found adds
	  nothing on top either (a customer who pays no tax stays so). A list of the customer's keeps the tax
	  that ERPNext found for them.
	- **The customer's address** is named and its words are left out, for a cashier who may not read
	  addresses. ERPNext refused the whole answer over them, and the till was left with "Not permitted" as
	  soon as a customer with an address was chosen.
	"""
	till, customer = asked.get("pos_profile"), asked.get("party")
	if not till or not customer or asked.get("party_type", "Customer") != "Customer":
		return frappe.call(get_party_details, **asked)
	details = _without_the_words_of_an_address(customer, asked)
	profile = frappe.db.get_value(
		"POS Profile", till, ["selling_price_list", "taxes_and_charges"], as_dict=True
	)
	if not profile:
		return details
	theirs = get_default_price_list(frappe.get_cached_doc("Customer", customer))
	if theirs and theirs != details.get("selling_price_list"):
		details["selling_price_list"] = theirs
		details["price_list_currency"] = frappe.db.get_value("Price List", theirs, "currency")
	if details.get("selling_price_list") == profile.selling_price_list and profile.taxes_and_charges:
		found = details.get("taxes_and_charges")
		if not found or (_adds_on_top(found) and not _adds_on_top(profile.taxes_and_charges)):
			details["taxes_and_charges"] = profile.taxes_and_charges
	return details


def _without_the_words_of_an_address(customer, asked):
	"""ERPNext's answer about a customer at a till, also for a login that may not read their address."""
	said = len(frappe.local.message_log)
	try:
		return frappe.call(get_party_details, **asked)
	except frappe.PermissionError:
		_only_the_address_was_refused(customer, asked.get("company"), said)
	# frappe.call takes this one word out, so that no browser can send it.
	known = frappe.get_newargs(_get_party_details, asked)
	details = _get_party_details(**known, ignore_permissions=True)
	for words in ADDRESS_WORDS:
		details.pop(words, None)
	return details


def _only_the_address_was_refused(customer, company, said):
	"""The customer is asked for as ERPNext does: whoever may not read them, or not in this company, stays
	refused. ``said``: how many messages stood before ERPNext's own refusal, which goes."""
	frappe.has_permission("Customer", "read", doc=customer, throw=True)
	validate_party_company("Customer", customer, company)
	del frappe.local.message_log[said:]


class TillSale:
	"""A till's sale to a customer who has an address (hook ``extend_doctype_class``), saved by a cashier
	who may not read it: ERPNext takes the words of the address onto the sale and asked for that right."""

	def set_missing_lead_customer_details(self, for_validate=False):
		said = len(frappe.local.message_log)
		try:
			return super().set_missing_lead_customer_details(for_validate)
		except frappe.PermissionError:
			if not cint(self.get("is_pos")) or self.flags.ignore_permissions:
				raise
			_only_the_address_was_refused(self.customer, self.company, said)
		asks = self.flags.ignore_permissions
		self.flags.ignore_permissions = True
		try:
			return super().set_missing_lead_customer_details(for_validate)
		finally:
			self.flags.ignore_permissions = asks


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
