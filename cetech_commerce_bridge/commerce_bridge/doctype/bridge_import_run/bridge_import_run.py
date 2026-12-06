# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

import frappe
from frappe import _
from frappe.model.document import Document

from cetech_commerce_bridge.wording import person_name


class BridgeImportRun(Document):
	"""One reading of a store's products. Only `cetech_commerce_bridge.woocommerce.catalogue_import` writes it."""

	def validate(self):
		if not self.flags.from_import:
			frappe.throw(
				_("An import run is written by the import and cannot be changed by hand."),
				frappe.ValidationError,
			)
		# The list and the page show the person's name; the login stays behind it, hidden.
		if self.started_by and not self.started_by_name:
			self.started_by_name = person_name(self.started_by)

	def on_trash(self):
		frappe.throw(
			_("An import run is a record of what happened and cannot be deleted."), frappe.ValidationError
		)
