# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

"""The seller's wish for one product at one shop, where it differs from the shop's set-up (delivery_setup.py).

It holds a wish and a note, never a price or a rule. One line for a product at a shop.
"""

import frappe
from frappe import _
from frappe.model.document import Document

from cetech_commerce_bridge import delivery_setup
from cetech_commerce_bridge.markets import store_name


class BridgeProductDelivery(Document):
	def validate(self):
		if not (self.product and self.external_instance):
			# The save asks for both, in its own words.
			return
		other = frappe.db.get_value(
			self.doctype,
			{"product": self.product, "external_instance": self.external_instance, "name": ("!=", self.name)},
			"name",
		)
		if other:
			frappe.throw(
				_("{0} already has a delivery wish for {1}. Open that one and change it.").format(
					self.product_name or self.product, store_name(self.external_instance)
				),
				frappe.ValidationError,
			)

	def on_update(self):
		delivery_setup.release(self.external_instance)

	def on_trash(self):
		delivery_setup.release(self.external_instance)
