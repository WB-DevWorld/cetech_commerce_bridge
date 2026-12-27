"""Whether ERPNext would let this login fill in the addresses of a document it is about to make.

ERPNext fills a customer's or a supplier's addresses into a selling or buying document each time one
is made, saved or submitted, and reads each address with the rights of whoever is signed in
(``erpnext.accounts.party.set_address_details``, ``frappe.contacts.doctype.address.address.
render_address``). Stock staff may make Delivery Notes and Purchase Receipts. Address is read by
sales, buying and accounts staff, and by stock staff only where the site gave them that right (the
suite's ``erpnext/staff/read_addresses.py``). So a login can hold the right to make the document and
still be refused, in ERPNext's own words, after a press that this app offered.

The guided pages ask here first. Where the answer is no they say who does it, in place of the button.

It reads only and it grants nothing: ERPNext asks again when the document is made.
"""

import frappe
from frappe import _

from cetech_commerce_bridge.one_page import once_a_page

ADDRESS = "Address"
BUYING = ("supplier", "supplier_address", "dispatch_address", "shipping_address")


@once_a_page
def closed(party_type, party, billing=None, shipping=None, also=()):
	"""The addresses ERPNext would read for a document of this party that this login may not read:
	the ones the document names, and the party's own where it names none. Empty when the login may
	read them all, and when there is none."""
	if not party:
		return []
	from erpnext.accounts.party import get_party_shipping_address
	from frappe.contacts.doctype.address.address import get_default_address

	names = [
		billing or get_default_address(party_type, party),
		shipping or get_party_shipping_address(party_type, party),
		*also,
	]
	return [
		name
		for name in dict.fromkeys(filter(None, names))
		if frappe.db.exists(ADDRESS, name) and not frappe.has_permission(ADDRESS, "read", doc=name)
	]


def of_selling(doc):
	"""For a Delivery Note of this Sales Order, or the Delivery Note itself: ``doc`` holds its
	``customer``, ``customer_address`` and ``shipping_address_name``."""
	if not doc:
		return []
	return closed(
		"Customer", doc.get("customer"), doc.get("customer_address"), doc.get("shipping_address_name")
	)


def of_buying(doctype, name):
	"""For a Purchase Receipt of this Purchase Order, or the Purchase Receipt itself."""
	if not name:
		return []
	meta = frappe.get_meta(doctype)
	doc = frappe.db.get_value(
		doctype, name, [field for field in BUYING if meta.has_field(field)], as_dict=True
	)
	if not doc:
		return []
	return closed(
		"Supplier",
		doc.get("supplier"),
		doc.get("supplier_address"),
		doc.get("dispatch_address"),
		also=(doc.get("shipping_address"),),
	)


def delivery_note_words():
	return _(
		"Someone with the Sales User role makes and submits the Delivery Note. ERPNext does not let your login read this customer's address, and it refuses a Delivery Note without that. A System Manager can let your role read addresses."
	)


def step_words():
	"""The same for the row of an order's steps, where there is room for a few words."""
	return _("for someone who may read the customer's address")


def purchase_receipt_words():
	return _(
		"Someone with the Purchase User role makes and submits the Purchase Receipt. ERPNext does not let your login read this supplier's address, and it refuses a Purchase Receipt without that. A System Manager can let your role read addresses."
	)
