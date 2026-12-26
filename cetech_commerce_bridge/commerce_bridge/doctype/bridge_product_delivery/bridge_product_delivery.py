# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

"""The seller's wish for one product at one shop, where it differs from the shop's set-up (delivery_setup.py).

It holds a wish and a note, never a price or a rule. One line for a product at a shop. A Medusa store
may be several shops, one for each of its sales channels: a line may then be for one sales channel
only, and the product has one line for the whole store and one for each channel at most.

A Medusa store is told the wish at once: the product's last change goes again with the wish as it is
now (``medusa/products.py``), so that a change that still waits on the send list carries it.
"""

import frappe
from frappe import _
from frappe.model.document import Document

from cetech_commerce_bridge import delivery_setup
from cetech_commerce_bridge.markets import store_name
from cetech_commerce_bridge.store_kinds import MEDUSA, kind_of


class BridgeProductDelivery(Document):
	def validate(self):
		self.medusa_sales_channel = (self.medusa_sales_channel or "").strip() or None
		if not (self.product and self.external_instance):
			# The save asks for both, in its own words.
			return
		self._check_channel()
		channel = self.medusa_sales_channel
		other = frappe.db.get_value(
			self.doctype,
			{
				"product": self.product,
				"external_instance": self.external_instance,
				"medusa_sales_channel": channel or ("is", "not set"),
				"name": ("!=", self.name),
			},
			"name",
		)
		if not other:
			return
		if channel:
			frappe.throw(
				_(
					"{0} already has a delivery wish for the sales channel {1} of {2}. Open that one and change it."
				).format(self.product_name or self.product, channel, store_name(self.external_instance)),
				frappe.ValidationError,
			)
		frappe.throw(
			_("{0} already has a delivery wish for {1}. Open that one and change it.").format(
				self.product_name or self.product, store_name(self.external_instance)
			),
			frappe.ValidationError,
		)

	def _check_channel(self):
		"""A sales channel is one of the lines of this Medusa store's connection."""
		channel = self.medusa_sales_channel
		if not channel or not self.has_value_changed("medusa_sales_channel"):
			return
		if kind_of(self.external_instance) != MEDUSA:
			frappe.throw(
				_(
					"For This Sales Channel Only is for a Medusa store, which may be several shops. {0} is one shop: leave the box empty."
				).format(store_name(self.external_instance)),
				frappe.ValidationError,
			)
		offered = delivery_setup.channels_of(self.external_instance)
		if channel in offered:
			return
		if not offered:
			frappe.throw(
				_(
					"The Store Connection of {0} lists no sales channel under Sales Channel for Each Medusa Sales Channel, so a wish cannot be for one of them. A System Manager adds the line there; or leave the box empty, and the wish is for every shop of the store."
				).format(store_name(self.external_instance)),
				frappe.ValidationError,
			)
		frappe.throw(
			_(
				"{0} is not one of the sales channels of {1}. Choose one of these, or leave the box empty for every shop of the store: {2}."
			).format(channel, store_name(self.external_instance), ", ".join(offered)),
			frappe.ValidationError,
		)

	def on_update(self):
		delivery_setup.release(self.external_instance)
		self._tell_the_store()

	def on_trash(self):
		delivery_setup.release(self.external_instance)

	def after_delete(self):
		self._tell_the_store()

	def _tell_the_store(self):
		"""A Medusa store that is sent products hears of the wish with the product's next change, which
		goes now. Never stops the save: the hourly round tells the store all the same."""
		if self.flags.product_is_going or kind_of(self.external_instance) != MEDUSA:
			return
		from cetech_commerce_bridge.medusa import products

		try:
			products.carry_delivery_wish(self.external_instance, self.product)
		except Exception:
			frappe.log_error(title=_("Store app: delivery wish not put on the send list"))
