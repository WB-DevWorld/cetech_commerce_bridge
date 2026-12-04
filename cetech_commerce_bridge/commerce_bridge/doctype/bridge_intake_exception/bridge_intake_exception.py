# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

import frappe
from frappe import _
from frappe.model.document import Document


class BridgeIntakeException(Document):
	"""What a take-in could not read into the PIM, kept as the store wrote it, with the reason.

	Written by `cetech_commerce_bridge.woocommerce.take_in_imported` only. A PIM Manager marks one
	Dealt With from its page or the list; a later run closes those it finds put right.
	"""

	def validate(self):
		if not self.flags.from_take_in:
			frappe.throw(
				_("An intake exception is written by the take-in. Use Dealt with to close it."),
				frappe.ValidationError,
			)

	def on_trash(self):
		if not self.flags.from_take_in:
			frappe.throw(
				_(
					"An intake exception is a record of what the store wrote and cannot be deleted. Use Dealt with to close it."
				),
				frappe.ValidationError,
			)
