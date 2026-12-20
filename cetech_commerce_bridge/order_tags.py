# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

"""Commerce platform and store order number on every order and what follows from it (Frank, 20 Dec 2026).

Frank: "is it clear which storefront and commerce platform each order is coming from? its vital that
you mark or tag them well." Three tags:

- **Storefront**: the Sales Channel (channels.py), one per storefront: each Medusa sales channel
  and each WooCommerce connection names its own ("CETECH Woo" for the first; more will follow).
- **Commerce platform**: the field ``commerce_platform``: Medusa or WooCommerce on the orders the
  store app makes; on anything else, ERPNext till for a till sale and ERPNext desk otherwise.
- **Store order number**: the field ``store_order_number``: the platform's own order number.

Both fields are made by the site's set-up (CETECH-ERPNext ``erpnext/bridge/order_tags.py``), never
when the app is installed; nothing is written until they are there. ERPNext copies them from a Sales
Order to its Delivery Note and Sales Invoice (same field name), and a Payment Entry takes them from
the document it pays (``fill_platform``). Only a tag: nothing here can stop a save.
"""

import frappe

PLATFORM = "commerce_platform"
ORDER_NUMBER = "store_order_number"
MEDUSA = "Medusa"
WOOCOMMERCE = "WooCommerce"
TILL = "ERPNext till"
DESK = "ERPNext desk"
ONLINE = (MEDUSA, WOOCOMMERCE)


def has_field(doctype, fieldname):
	return bool(frappe.get_meta(doctype).has_field(fieldname))


def tag_order(doc, platform, number):
	"""Put the platform and the platform's order number on a document. Returns True when either was put."""
	tagged = False
	if platform and has_field(doc.doctype, PLATFORM):
		doc.set(PLATFORM, platform)
		tagged = True
	if number and has_field(doc.doctype, ORDER_NUMBER):
		doc.set(ORDER_NUMBER, str(number)[:140])
		tagged = True
	return tagged


def platform_for_kind(kind):
	"""The commerce platform of a store kind (store_kinds.py): Medusa, else WooCommerce."""
	from cetech_commerce_bridge.store_kinds import MEDUSA as MEDUSA_KIND

	return MEDUSA if kind == MEDUSA_KIND else WOOCOMMERCE


def own_platform(doc):
	"""ERPNext till for a till sale, ERPNext desk for anything else typed in ERPNext."""
	return TILL if doc.get("is_pos") or doc.doctype == "POS Invoice" else DESK


def fill_platform(doc, method=None):
	"""Validate: a document with no platform gets one. A Payment Entry takes the platform and store order
	number of the first document it pays that has them; anything else gets ERPNext till or desk."""
	if not has_field(doc.doctype, PLATFORM):
		return
	if doc.doctype == "Payment Entry" and not doc.get(PLATFORM):
		for row in doc.get("references") or []:
			doctype, name = row.get("reference_doctype"), row.get("reference_name")
			if not doctype or not name or not has_field(doctype, PLATFORM):
				continue
			values = frappe.db.get_value(
				doctype,
				name,
				[PLATFORM, ORDER_NUMBER] if has_field(doctype, ORDER_NUMBER) else [PLATFORM, PLATFORM],
				as_dict=False,
			)
			if values and values[0]:
				doc.set(PLATFORM, values[0])
				if (
					has_field(doc.doctype, ORDER_NUMBER)
					and values[1] != values[0]
					and not doc.get(ORDER_NUMBER)
				):
					doc.set(ORDER_NUMBER, values[1])
				return
	if not doc.get(PLATFORM):
		doc.set(PLATFORM, own_platform(doc))
	elif doc.get(PLATFORM) == DESK and own_platform(doc) == TILL:
		doc.set(PLATFORM, TILL)
