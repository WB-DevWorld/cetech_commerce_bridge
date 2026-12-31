# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

import frappe
from frappe import _
from frappe.model.document import Document


class BridgeApprovedProduct(Document):
	"""One product at one shop that is sent approved products by themselves. Written by
	`woocommerce.auto_send`; nobody edits it."""

	def validate(self):
		if not self.flags.from_store_app:
			frappe.throw(
				_(
					"This is written by the store app. Put right what it names; the product is tried again within the hour."
				),
				frappe.ValidationError,
			)
