# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

"""The page of an order or of a product in the shop's own admin, one press away.

Some of a person's work is done at the shop: money that came by hand is confirmed there, and a product's
code (its SKU) is corrected there. The page of an order said so and left the person to sign in to the shop
and look the order or the product up by its number. Now the page has a button that opens it, in a new tab.

Only WooCommerce shops have it: their admin stands at the address the store app already reads. A Medusa
store may have its admin at another address or none at all, and nothing the store app reads says which.

It opens a page and nothing more. Who may see or change something there is decided by the shop's own login.
"""

from urllib.parse import urlsplit

import frappe
from frappe import _

from cetech_commerce_bridge.one_page import once_a_page
from cetech_commerce_bridge.store_kinds import CONNECTION, OWN_FOLDER, kind_of

ACTION = "shop"


def order_page(order):
	"""The address of this order in the shop's admin, or None."""
	return _page_of(order.external_instance, order.store_order_id)


def order_button(order):
	"""The button that opens this order at the shop, in a list, or an empty list where there is none."""
	return _button(order_page(order), _("Open this order in the shop"))


def money_button(order):
	"""The same for an order whose money somebody at the shop still has to confirm. A shop's own Mobile Money
	list sets the order's status by itself; a status set by hand leaves the payment unconfirmed there."""
	found = order_button(order)
	for button in found:
		button["does"] = _(
			"It opens in a new tab, with your own login at the shop. Does the shop have a list of its Mobile Money payments? Then confirm the payment in that list, and leave the order's status alone."
		)
	return found


def product_button(order, line):
	"""The same for the product of one of its lines, as ``simple._lines`` gives them."""
	return _button(
		_page_of(order.external_instance, line.get("shop_product")), _("Open the product in the shop")
	)


def _button(address, label):
	if not address:
		return []
	return [
		{
			"action": ACTION,
			"label": label,
			"url": address,
			"ask": None,
			"does": _("It opens in a new tab, with your own login at the shop."),
		}
	]


def _page_of(store, number):
	# WordPress keeps orders and products under one kind of number. Where WooCommerce keeps its orders in
	# tables of its own, it leads this address on to the order's page there.
	number = str(number or "").strip()
	base = _admin(store) if number.isdecimal() and number.isascii() else None
	return f"{base}/post.php?post={number}&action=edit" if base else None


@once_a_page
def _admin(store):
	"""Where the admin of this shop stands, or None."""
	if not store or kind_of(store) in OWN_FOLDER:
		return None
	address = str(frappe.db.get_value(CONNECTION, store, "store_address") or "").strip().rstrip("/")
	parts = urlsplit(address)
	if parts.scheme not in ("https", "http") or not parts.hostname:
		return None
	return f"{address}/wp-admin"
