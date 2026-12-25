# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

import frappe
from frappe import _
from frappe.model.document import Document


class BridgeErasure(Document):
	"""That a customer's details were erased: who did it, when, and how many records. Never whose."""

	def validate(self):
		if not self.flags.from_erasing or not self.is_new():
			frappe.throw(
				_("This is a record of what was done, and it cannot be written or changed by hand."),
				frappe.ValidationError,
			)

	def on_trash(self):
		frappe.throw(
			_("This is a record of what was done, and it cannot be deleted."), frappe.ValidationError
		)
