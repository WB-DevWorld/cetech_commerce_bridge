# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

"""Invoices and orders between CETECH's own companies are exact to the pesewa (Frank, 21 Dec 2026).

ERPNext rounds a document's grand total to whole cedis unless Disable Rounded Total is ticked. At
the till and for customers that stays. Between a business and the shop (ADR-0011 in CETECH-ERPNext)
no coins change hands, and the staging rehearsal of 20 Dec 2026 showed each inter-company invoice
losing its pesewas to Round Off (116.39 invoiced, 116.00 owed). Frank chose "Exact to the pesewa".

So a Sales Invoice or Sales Order to an internal Customer, and a Purchase Invoice or Purchase Order
from an internal Supplier, gets Disable Rounded Total ticked before ERPNext works out its totals.
Returns follow, since they are made from such invoices. Nothing else is changed, and nothing here
can stop a save.
"""

import frappe

FIELD = "disable_rounded_total"
PARTY = {
	"Sales Invoice": ("Customer", "customer", "is_internal_customer"),
	"Sales Order": ("Customer", "customer", "is_internal_customer"),
	"Purchase Invoice": ("Supplier", "supplier", "is_internal_supplier"),
	"Purchase Order": ("Supplier", "supplier", "is_internal_supplier"),
}


def is_internal(doc):
	"""True when the document's customer or supplier is one of CETECH's own companies."""
	party_doctype, party_field, flag = PARTY.get(doc.doctype, (None, None, None))
	party = doc.get(party_field) if party_field else None
	if not party:
		return False
	return bool(frappe.get_cached_value(party_doctype, party, flag))


def exact_between_own_companies(doc, method=None):
	"""before_validate: tick Disable Rounded Total on a document between own companies."""
	if doc.docstatus != 0 or not frappe.get_meta(doc.doctype).has_field(FIELD):
		return
	if is_internal(doc) and not doc.get(FIELD):
		doc.set(FIELD, 1)
