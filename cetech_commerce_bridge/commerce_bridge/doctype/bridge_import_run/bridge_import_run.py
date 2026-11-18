# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

import frappe
from frappe import _
from frappe.model.document import Document


class BridgeImportRun(Document):
	"""One reading of a store's products. Only `cetech_commerce_bridge.woocommerce.catalogue_import` writes it."""

	def validate(self):
		if not self.flags.from_import:
			frappe.throw(
				_("An import run is written by the import and cannot be changed by hand."),
				frappe.ValidationError,
			)

	def on_trash(self):
		frappe.throw(
			_("An import run is a record of what happened and cannot be deleted."), frappe.ValidationError
		)
