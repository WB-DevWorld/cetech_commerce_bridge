# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

import frappe
from frappe import _
from frappe.model.document import Document


class BridgeIntakeBatch(Document):
	"""One approval of several store products. Written by the intake, never by hand; undone with its button."""

	def validate(self):
		if not self.flags.from_intake:
			frappe.throw(
				_("An intake batch is a record of an approval and cannot be changed by hand."),
				frappe.ValidationError,
			)

	def on_trash(self):
		frappe.throw(
			_("An intake batch is a record of an approval and cannot be deleted. Use Undo this batch."),
			frappe.ValidationError,
		)
