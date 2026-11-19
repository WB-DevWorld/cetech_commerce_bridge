# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

import frappe
from frappe import _
from frappe.model.document import Document


class BridgeDifference(Document):
	"""One difference the comparison found. Written by `woocommerce.comparison`; a person marks it with its buttons."""

	def validate(self):
		if not self.flags.from_comparison:
			frappe.throw(
				_("A difference is written by the comparison. Use Seen or Resolved on its page."),
				frappe.ValidationError,
			)

	def on_trash(self):
		frappe.throw(_("A difference is kept as a record. Mark it Resolved instead."), frappe.ValidationError)
