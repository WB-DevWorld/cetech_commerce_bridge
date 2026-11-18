# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

import frappe
from frappe import _
from frappe.model.document import Document


class BridgeStoreProduct(Document):
	"""One product as a store has it. Only `cetech_commerce_bridge.woocommerce.catalogue_import` writes it."""

	def autoname(self):
		# One line for one product at one store, whatever its title: the import finds it again by name.
		self.name = f"{self.external_instance}-{self.store_id}"

	def validate(self):
		if not self.flags.from_import:
			frappe.throw(
				_("A store product is brought in by an import and cannot be changed by hand."),
				frappe.ValidationError,
			)

	def on_trash(self):
		if not self.flags.from_import:
			frappe.throw(
				_("A store product is kept as a record of what the store had and cannot be deleted by hand."),
				frappe.ValidationError,
			)
