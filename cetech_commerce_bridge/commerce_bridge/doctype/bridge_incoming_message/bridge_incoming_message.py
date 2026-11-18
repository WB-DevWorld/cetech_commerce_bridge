# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

import frappe
from frappe import _
from frappe.model.document import Document


class BridgeIncomingMessage(Document):
	"""One line of the incoming list. Only `cetech_commerce_bridge.receiving` writes it."""

	def validate(self):
		if not self.flags.from_incoming_list:
			frappe.throw(
				_(
					"An incoming message is written by the incoming list and cannot be changed by hand. "
					"Use the buttons on its page."
				),
				frappe.ValidationError,
			)

	def on_trash(self):
		frappe.throw(
			_(
				"An incoming message is kept as a record and cannot be deleted. "
				"To leave one alone, use Set aside on its page."
			),
			frappe.ValidationError,
		)

	def before_rename(self, old, new, merge=False):
		frappe.throw(
			_(
				"An incoming message cannot be renamed. Its name is only a reference; the Message box says what it is."
			),
			frappe.ValidationError,
		)
