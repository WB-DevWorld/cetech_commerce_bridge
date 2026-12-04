# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

import frappe
from frappe import _
from frappe.model.document import Document


class BridgeOutgoingChange(Document):
	"""One line of the send list. Only `cetech_commerce_bridge.sending` writes it."""

	def onload(self):
		from cetech_commerce_bridge.wording import full_names

		self.set_onload("full_names", full_names(self, ("decided_by",)))

	def validate(self):
		if not self.flags.from_send_list:
			frappe.throw(
				_(
					"An outgoing change is written by the send list and cannot be changed by hand. "
					"Use the buttons on its page."
				),
				frappe.ValidationError,
			)

	def on_trash(self):
		frappe.throw(
			_(
				"An outgoing change is kept as a record and cannot be deleted. "
				"To stop one that has not gone out, use Cancel this change on its page."
			),
			frappe.ValidationError,
		)

	def before_rename(self, old, new, merge=False):
		frappe.throw(
			_(
				"An outgoing change cannot be renamed. Its name is only a reference; the Change box says what it is."
			),
			frappe.ValidationError,
		)
