# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

import frappe
from frappe import _
from frappe.model.document import Document


class BridgeHandlingAttempt(Document):
	"""What one attempt at an incoming message did. Only `cetech_commerce_bridge.receiving` writes it, once."""

	def validate(self):
		if not self.flags.from_incoming_list or not self.is_new():
			frappe.throw(
				_("A handling attempt is a record of what happened and cannot be changed."),
				frappe.ValidationError,
			)

	def on_trash(self):
		frappe.throw(
			_("A handling attempt is a record of what happened and cannot be deleted."),
			frappe.ValidationError,
		)

	def before_rename(self, old, new, merge=False):
		frappe.throw(
			_("A handling attempt cannot be renamed. Its name is only a reference."), frappe.ValidationError
		)
