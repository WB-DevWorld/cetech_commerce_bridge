# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

import frappe
from frappe import _
from frappe.model.document import Document


class BridgeStoreOrder(Document):
	"""One order as the store has it, and what became of it in ERPNext. Filled by the store app."""

	def validate(self):
		if not self.flags.from_orders:
			frappe.throw(
				_("A store order is filled by the store app and cannot be changed by hand."),
				frappe.ValidationError,
			)

	def on_trash(self):
		frappe.throw(_("A store order is kept."), frappe.ValidationError)
