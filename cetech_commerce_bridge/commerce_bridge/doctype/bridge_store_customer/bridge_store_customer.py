# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

import frappe
from frappe import _
from frappe.model.document import Document


class BridgeStoreCustomer(Document):
	"""A store's customer number and the ERPNext Customer it belongs to. Kept by the store app."""

	def validate(self):
		if not self.flags.from_orders:
			frappe.throw(
				_("A store customer is kept by the store app and cannot be changed by hand."),
				frappe.ValidationError,
			)

	def on_trash(self):
		frappe.throw(_("A store customer is kept."), frappe.ValidationError)
