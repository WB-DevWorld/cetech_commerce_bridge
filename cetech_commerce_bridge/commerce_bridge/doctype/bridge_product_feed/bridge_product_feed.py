# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

"""One product feed in Google's format: what goes in, and the last file made from it.

Saving a feed reads ERPNext's Price List to check its currency; it changes nothing there.
"""

import re

import frappe
from frappe import _
from frappe.model.document import Document

from cetech_commerce_bridge.google_feed import DEFAULT_PRODUCT_PAGE

# A web address on its own: http or https, a host name, perhaps a port, and no page after it.
ADDRESS = re.compile(r"^https?://[a-z0-9](?:[a-z0-9.-]*[a-z0-9])?(?::\d{1,5})?$", re.IGNORECASE)


class BridgeProductFeed(Document):
	def validate(self):
		self.feed_name = (self.feed_name or "").strip()
		self.shop_address = clean_shop_address(self.shop_address)
		self.product_page = clean_product_page(self.product_page)
		self._check_price_list()
		self._check_warehouses()

	def _check_price_list(self):
		if not self.price_list:
			return
		row = frappe.db.get_value("Price List", self.price_list, ["currency", "selling"], as_dict=True)
		if not row:
			return
		if not row.selling:
			frappe.throw(
				_(
					"The price list {0} is not for selling. Choose a selling price list, such as Standard Selling."
				).format(self.price_list),
				frappe.ValidationError,
			)
		if self.currency and row.currency and row.currency != self.currency:
			frappe.throw(
				_(
					"The price list {0} is in {1}, but this feed is in {2}. Choose a price list in {2}, or change the currency of the feed."
				).format(self.price_list, row.currency, self.currency),
				frappe.ValidationError,
			)

	def _check_warehouses(self):
		seen = set()
		for row in self.warehouses or []:
			if row.warehouse in seen:
				frappe.throw(
					_("The warehouse {0} is in the list twice. Remove one of the two lines.").format(
						row.warehouse
					),
					frappe.ValidationError,
				)
			seen.add(row.warehouse)


def clean_shop_address(value):
	"""The shop's address without a trailing slash. Refuses one that is not a web address."""
	text = (value or "").strip().rstrip("/")
	if not ADDRESS.match(text):
		frappe.throw(
			_(
				"The shop address has to be a web address on its own, starting with https:// or http://, such as https://cetechbpa.com. Leave out any page after it."
			),
			frappe.ValidationError,
		)
	return text


def clean_product_page(value):
	"""The address of a product's page: it starts with a slash and holds {slug} once."""
	text = (value or "").strip() or DEFAULT_PRODUCT_PAGE
	if not text.startswith("/") or text.count("{slug}") != 1 or re.search(r"\s", text):
		frappe.throw(
			_(
				"The address of a product's page has to start with / and hold {slug} once, with no spaces, such as /product/{slug}/."
			),
			frappe.ValidationError,
		)
	return text
