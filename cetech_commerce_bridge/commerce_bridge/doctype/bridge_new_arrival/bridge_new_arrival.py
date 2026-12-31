# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

import frappe
from frappe import _
from frappe.model.document import Document


class BridgeNewArrival(Document):
	"""One product or choice that the store app made at a shop. Written by `woocommerce.arrivals`; a
	person may only leave it to a person, with its button."""

	def validate(self):
		if not self.flags.from_store_app:
			frappe.throw(
				_(
					"This is written by the store app. To keep the store app away from this product, use Leave it to a person."
				),
				frappe.ValidationError,
			)
