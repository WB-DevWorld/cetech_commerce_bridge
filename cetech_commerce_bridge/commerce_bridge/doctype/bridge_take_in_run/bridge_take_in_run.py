# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

import frappe
from frappe import _
from frappe.model.document import Document


class BridgeTakeInRun(Document):
	"""One run of Take in as imported. Only `cetech_commerce_bridge.woocommerce.take_in_imported` writes it."""

	def validate(self):
		if not self.flags.from_take_in:
			frappe.throw(
				_("A take-in run is written by the take-in and cannot be changed by hand."),
				frappe.ValidationError,
			)

	def on_trash(self):
		frappe.throw(
			_("A take-in run is a record of what happened and cannot be deleted."), frappe.ValidationError
		)
